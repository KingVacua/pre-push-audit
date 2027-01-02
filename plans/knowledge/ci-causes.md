# CI causes

One entry per live break. Each entry names the cause, the evidence, and the rule that stops it coming back. The numbers (K-1, K-2, ...) are the same in every KingVacua repository that keeps this file. K-7 is the workflow-only gap in rule P9; the rest are listed in the repositories that met them.

Reserved K numbers: K-5, K-6, K-84, K-85.

## 2026-12-14 - start check used exact content text (K-1) - VacuaInterval-RiftWardens

Seen: 2026-12-14

Symptom: the `godot` `headless` job went red after a chapter was renamed even though the new chapter opened correctly.

Status: closed.

Cause (K-1): the start check looked for the exact text `Open chapters: prologue`. A chapter was renamed, so the `godot` `headless` job went red even though the new chapter opened correctly. The job log held the new chapter name and the check still held the old text.

Evidence: the `.github/workflows/godot.yml` `headless` job log held the new chapter name and the check held the old text `Open chapters: prologue`.

Fixed by: the program now prints `START OK` and `.github/workflows/godot.yml` checks for that marker instead of the chapter text.

Did not work: changing the chapter name or loosening the job check did not help; the check still depended on the old text.

Guard: P1

Prevention (K-1): a check must test a rule or a marker, never exact content text.

## 2026-12-14 - red on main after a green PR (K-2) - VacuaInterval-RiftWardens

Seen: 2026-12-14

Symptom: PR #2 passed, then its merge commit on `main` went red.

Status: closed.

Cause (K-2): PR #2 was green, then its merge commit `9980fa9` went red on `main`. Runs 49253475200 and 49256537391 failed. The cause was unknown at the time, and a file-mode fix did not help.

Evidence: PR #2 passed before merge; run 49253475200 (commit `9980fa9`) and run 49256537391 (commit `45f592c`) failed on `main` in workflow `pre-push audit`.

Fixed by: P21 covers it (`scripts/check_checker_drift.py`). After every merge, check the newest run on `main`, not only the PR run.

Did not work: the cause was unknown at the time, and a file-mode fix did not help.

Guard: P21

Prevention (K-2): after every merge, check the newest run on main, not only the PR run.

## 2026-12-14 - gate ran with no test runner (K-3) - VacuaInterval-RiftWardens

Seen: 2026-12-14

Symptom: the `pre-push audit` gate went red in seven seconds with `PUSH BLOCKED — 1 failure(s)`.

Status: closed.

Cause (K-3): the `pre-push audit` gate ran on commit `45f592c` without a test runner. The gate found tests, but `pytest` was not installed, so it fell back to `python3 -m unittest`; that import failed with `ModuleNotFoundError: No module named 'pytest'`. The job went red in seven seconds with `PUSH BLOCKED — 1 failure(s)`.

Evidence: run 49256537391 on `45f592c`; the job went red in seven seconds with `PUSH BLOCKED — 1 failure(s)` and `ModuleNotFoundError: No module named 'pytest'`.

Fixed by: the workflow now sets up Python with setup-python and installs the tools it needs before the gate runs. P41 (`scripts/check_gate_tools.py`) checks every workflow step that runs pytest, ruff, a script known to import pytest or the audit gate against the tools installed earlier in the same job.

Did not work: falling back to `python3 -m unittest` failed with `ModuleNotFoundError: No module named 'pytest'`.

Guard: P41

Prevention (K-3): a gate installs what it needs and fails loud when a tool is missing; it never guesses a fallback runner. Run `python3 scripts/check_gate_tools.py <repo-root> --repo-name KingVacua/<repo>` after workflow or gate changes; P41 fails a missing pytest or ruff install and a Python import-error path that falls back to another test runner.

## 2026-12-14 - red runs on old commits look like live breaks (K-4) - all repos

Seen: 2026-12-14

Symptom: old failed runs stayed red and looked like a live break after `main` was green.

Status: closed.

Cause (K-4): Actions still showed red after `main` turned green, because each old run ran the old workflow at an old commit. A failed run on an older commit looked like a live break.

Evidence: the old failed runs stayed red on the Actions run list after `main` turned green; each old run still pointed at an old commit and the old workflow.

Check first (K-4): Compare the failed run's head SHA with the newest commit on main; if they differ, the red run is old and there is nothing to fix. The sweep now runs inside the repo as `scripts/find_live_breaks.py` in `.github/workflows/live-breaks.yml`, and P26 reads the newest run per workflow.

Fixed by: `scripts/find_live_breaks.py` reads the 18 repositories from `uptime/repos.txt`, compares a failed run's head SHA with the current head of `main` and skips any run on an older commit, opens one issue per repo for a live break, and comments on and closes it when the repo's main head is green again.

Did not work: looking only at old red runs on the Actions page did not show which commit was current.

Guard: P40

Prevention (K-4): when checking failures, compare a failed run's head SHA with the current head of main and skip any run on an older commit.

## 2026-12-14 - a repo whose CI ignores the workflow folder cannot catch a workflow break (K-7) - my-device, vacua-inbox

Seen: 2026-12-14

Symptom: a pull request that changed only `.github/workflows/**` merged with zero checks.

Status: closed.

Cause (K-7): `my-device` and `vacua-inbox` only ran on data paths. A pull request that changed only `.github/workflows/**` started no job and merged with zero checks, so a workflow break could not be caught.

Evidence: `my-device` and `vacua-inbox` each had `.github/workflows/validate.yml`; it ran only on data paths before the fix, so neither repo had a job for a workflow path change.

Fixed by: both repos now have `.github/workflows/workflow-check.yml` with a job on `pull_request` and `push` for paths `.github/workflows/**`; fixed in both `my-device` and `vacua-inbox`.

Did not work: no job ran for workflow-only changes, so tests in other paths did not catch the break.

Guard: P9

Prevention (K-7): every repo that holds a workflow needs at least one job that runs on a workflow path change.

## 2026-12-14 - pin every action to a full commit SHA (K-8) - 10 repos

Seen: 2026-12-14

Symptom: the workflow audit found 31 findings in 10 repos for `uses:` lines on moving tags.

Status: closed.

Cause (K-8): 31 findings across 10 repos used moving action tags in `.github/workflows` instead of a full commit SHA.

Evidence: the workflow audit found 31 findings across 10 repos where a `uses:` line in `.github/workflows` used a moving tag.

Fixed by: every `uses:` line was pinned to a full 40-character commit SHA with the release in a comment; `scripts/check_workflows.py` checks the pin and the comment.

Did not work: updating one workflow file did not help; moving tags kept the pin inconsistent.

Guard: P2

Prevention (K-8): a uses line always ends in a 40-character SHA with the release in a comment.

## 2026-12-14 - the workflow checker stopped on a secret it does not need (K-9) - pre-push-audit

Seen: 2026-12-14

Symptom: the workflow checker stopped in under one second with `::error title=GH_TOKEN missing::`.

Status: closed.

Cause (K-9): the step `Check every repository` opened with a guard on `GH_TOKEN`. The secret does not exist in this repository, so the guard printed `::error title=GH_TOKEN missing::` and ran `exit 1` before the step listed or cloned a single repository. The token was needed for one thing only: the call to `GET /user/repos`. Every one of the 18 repositories is public, and `contract/contract.json` already names all of them, so the list costs no token. The repositories in the contract are the same 18 that the authenticated call returned.

Evidence: run 49387069989 (workflow `workflow checker`, run 28), job `check` (152000882062), step `Check every repository`, commit 7b2980b. The log says `::error title=GH_TOKEN missing::Add a GH_TOKEN secret that can read every repository.` and then `Process completed with exit code 1.`. The check-run annotation points at `.github/workflows/check-workflows.yml` line 103. The step started and ended at 20:37:50, under one second, so no clone failed: the step never reached the loop. The step `Test the checker` and the step `Check the repo contract` passed before it, so the contract and the tests were not the cause. The run before this one had the same shape: this guard has failed every run since the workflow was added.

The known causes K-1 to K-8 do not fit the break. K-7 fits what the fix uncovered: `apollyon-core` has no workflow file at all, so `check_all.py` reports `P9 no workflow file exists`. That gap was real and is now closed in apollyon-core.

Fixed by: `scripts/repo_list.py` prints the repositories from `contract/contract.json`, and the step reads that list. The script also asks GitHub, with no token, for the public repositories of the owner: a repository that GitHub shows and the contract does not list is a warning, and so is a contract repository that GitHub does not show as public. The clone loop needs no token for a public repository; `GH_TOKEN` stays optional in the step for a repository that is private. The `missing` list of this repository in `uptime/health-table.json` no longer names `GH_TOKEN`, so the heartbeat tries a re-run again. `apollyon-core` got `.github/workflows/ci.yml`, which checks the two files that repository holds. The guard is `scripts/check_workflow_secrets.py` (P39): it reads every workflow step that calls a script under `scripts/` and fails a required guard on a missing secret when every script in that step needs no token (and works on public data) or treats the token as optional. It also fails a workflow comment that marks an optional secret required (`# Requires: GH_TOKEN` or `# Needs: GH_TOKEN`). Findings name the file, line and exact reason, and tests in `tests/test_workflow_secrets.py` cover the clean and failing shapes.

Final shape: the checker no longer stops on a missing secret. A new repository that is not in the contract is named in a warning, not skipped in silence, and a contract repository that cannot be cloned stops the run with the repository name in the summary. The guard is gone, so the check runs on the first push after the merge and reports what it finds. `tests/test_repo_list.py` holds 7 tests: the sorted list, both warnings, a network error that must not fail the run, a contract with no repositories, a bad name, and the shipped contract of 18 repositories.

Did not work: waiting for a `GH_TOKEN` secret did not work; the secret did not exist and public data needs no token.

Guard: P39

Prevention (K-9): a check that runs on public data must not stop on a secret it does not need. Before you add a guard on a secret, ask whether the data is public: a public repository clones, and lists, without a token. A guard that fails fast hides every finding behind it, and a check that has never passed has never checked anything. Put the secret on the one step that needs it, and keep the repository list in a file that the tests guard. Run `python3 scripts/check_workflow_secrets.py <repo-root> --repo-name KingVacua/<repo>` after changing a workflow step that guards on a secret; P39 fails a required guard on a public-data or optional-token script, and a workflow header that marks an optional token required.

## 2026-12-15 - two workflows pushed to main at the same time (K-10) - pre-push-audit

Seen: 2026-12-15

Symptom: a writer to `main` failed with `! [rejected] main -> main (fetch first)` after another writer pushed.

Status: closed.

Cause (K-10): two workflows commit to `main` in this repository: `.github/workflows/heartbeat.yml` (workflow `uptime`) and `.github/workflows/self-check.yml` (jobs `check` and `keepalive`). Each had its own concurrency group (`uptime-report` for the heartbeat, `self-check-push` for both self-check jobs), so one writer could push while the other was in the middle of its own push. Both commit steps ran `git pull --rebase` before `git push`, but neither retried after a refused push, so the writer that lost the race ended the run in failure. The same shape was found in Orca on the same day: run 100 of `Apollyon heartbeat` failed twice at the step `Commit refreshed snapshot` with `! [rejected] main -> main (fetch first)`, after `self-check` pushed `b6b366e` to `main` in the same few minutes. The fix was then proved in Orca run 101: its first push was refused, it re-synced with `origin/main`, and its second push landed as `f28cde7`.

Evidence: Orca run 49439711679, job 152185706315 (attempt 1) and job 152189149125 (attempt 2), step `Commit refreshed snapshot`, commit `df34619`. The log shows the local commit `[main 5bc4727] heartbeat: refresh status snapshot [skip ci]`, then `! [rejected] main -> main (fetch first)` and `error: failed to push some refs to 'https://github.com/KingVacua/Orca'`. Attempt 2 checked out the same old head `df34619` and failed the same way, while `main` already held `b6b366e` from the self-check run. In this repository at commit `e286597`, `.github/workflows/heartbeat.yml` had `concurrency: group: uptime-report` and `.github/workflows/self-check.yml` had `group: self-check-push` in both jobs; the two commit steps ended with `git push --quiet origin HEAD:main` and had no retry. A refused push was therefore a failed run with no second route. The known causes K-1 to K-9 do not fit this break: the token had `Contents: write`, the local commit succeeded, no protected-branch rule refused the push, the git identity was set, and the tree was clean.

Fixed by: both writers now share the concurrency group `status-writers-main`. `.github/workflows/heartbeat.yml` uses that group at workflow level and its commit step re-syncs with `origin/main`, keeps its own report, and retries the push once; a second refusal prints `::error title=Report not written::` and exits 1. `.github/workflows/self-check.yml` uses the same group for the `check` and `keepalive` jobs, and both of its commit steps now re-sync and retry once the same way, failing with `::error title=Status not written::` or `::error title=Keepalive not written::` on a second refusal. No check is weakened and no step has `|| true`. Added `tests/test_workflow_writers.py` (P29) to require every scheduled workflow that pushes to `main` to use `status-writers-main` on each pushing job and retry the push once.

Did not work: running `git pull --rebase` before the push did not work when two writers raced; the second push still failed without a retry.

Guard: P29

Prevention (K-10): every workflow that pushes to `main` shares one concurrency group with every other writer to `main`, and the group is named `status-writers-main` in every KingVacua repository so the rule is easy to check. A commit step that pushes to `main` re-syncs with `origin main` and retries the push once before it fails. A refused push must end the run with one clear error line; it must never pass in silence.

## 2026-12-16 - stale self-check template copies failed the canonical comparison (K-11) - pre-push-audit, Orca, VacuaInterval, automations

Seen: 2026-12-16

Symptom: the nightly checker failed on `main` with three P22 findings for stale self-check copies.

Status: closed.

Cause (K-11): P22 now compares every repository's `.github/self-check/self_check.py` with the canonical `scripts/self_check.py` in this repository, and P22 also checks that each repository's `.github/workflows/self-check.yml` equals the workflow rendered from that template. Three repositories held copies that were older than the canonical file: the Orca copy was 30010 bytes, and the VacuaInterval and automations copies were 29630 bytes, against 29691 bytes for the canonical file. The difference was only in comments, except that Orca's copy and workflow still had an extra `push:` trigger and the matching `if:` condition. A copy of the canonical file alone would not have passed the render check either, because the committed `self-check.yml` files came from the older template. The nightly workflow checker therefore failed on main with three P22 findings.

Evidence: run 49691754159 (workflow `workflow checker`, job `check`, step `Check every repository`), commit 02cf1b17. The step reported stale copies of the template in `KingVacua/Orca/.github/self-check/self_check.py`, `KingVacua/VacuaInterval/.github/self-check/self_check.py` and `KingVacua/automations/.github/self-check/self_check.py`. Both the canonical file and the three copies define `workflow_text(cron, keepalive_cron)` and `NotFound`, so the canonical file did not change shape in a way that an old copy could never match; a byte diff showed the real differences in comments and (in Orca) the extra trigger. The known causes K-1 to K-10 do not fit this break: this was not a missing secret, a push race, or another workflow failure, and no repo-name line was in the diff, so ignoring a line would have weakened P22.

Fixed by: in each of the three repositories, the canonical `scripts/self_check.py` was copied verbatim over `.github/self-check/self_check.py`, and `.github/workflows/self-check.yml` was re-rendered from the canonical template with the two cron lines that repository already used (Orca: `9-54/15 * * * *` and `7 4 1 * *`; VacuaInterval and automations: `9,24,39,54 * * * *` and `8 4 1 * *`). The canonical file was not changed. One PR per repository (Orca #27, VacuaInterval #73, automations #19) was opened, passed every check, and was merged. With the copies in line, P22 reported 0 findings and the next workflow checker run on main passed.

Did not work: copying only the Python file did not work because the committed workflow still came from the old template.

Guard: P22

Prevention (K-11): when the canonical `scripts/self_check.py` changes, copy it to every repository's `.github/self-check/self_check.py` and re-render every `.github/workflows/self-check.yml` from the new canonical template in the same change, keeping each repository's own cron lines. From the drifted repository, the exact one-line fix is `cp ../pre-push-audit/scripts/self_check.py .github/self-check/self_check.py` and for the heal script `cp ../pre-push-audit/scripts/heal_missed_schedules.py .github/self-check/heal_missed_schedules.py`; keep the same mode and open one PR. Never edit the canonical file to match an old copy, and never weaken the comparison to hide a stale copy. If the copy has a local change the canonical file lacks, read the whole change in `docs/SERVICE-RUNBOOK.md`; promote it only when it is stricter or equal and canonical's full gate passes, and keep canonical strictest. The P22 hardening promoted from automations adds secret redaction, the shared non-blocking state lock, DST-safe repeated and missing local hours, timezone/unknown schedule field and script/cron validation, strict state schema, full-disk write errors as `InputError`, short skip reasons and nonzero exits on state read/save failures; `tests/test_self_check_hardening.py` and `tests/test_copy_drift_schedule.py` name and guard them. The catch-all HTTP 500 skip path around enable, rerun and dispatch is not promoted because canonical `tests/test_self_check.py::test_a_dispatch_500_is_not_recorded_as_skipped` requires fail-fast; sync the automations copy back and tighten its two old skip tests rather than weaken canonical; canonical's own old `test_keeper_hardening.py::HealHardeningTest` expectations for corrupt or unknown state and duplicate cron lines are tightened the same way.

## 2026-12-16 - action pins drifted between workflow files (K-12) - VacuaInterval, VacuaInterval-RiftWardens, vacua-bridge, vacua-site

Seen: 2026-12-16

Symptom: the checker reported 10 P24 findings for mixed action pins across four repos.

Status: closed.

Cause (K-12): P24 requires every workflow file in a repository to pin an action to the same full lowercase 40-character commit SHA. Four repositories held more than one release pin for the same action in different workflow files, because a workflow was added or updated later with a different valid pin and the other copies were not changed at the same time. VacuaInterval had `actions/upload-artifact` v4.6.2 in `ecosystem-lint.yml` against v7.0.2 in `apollyon-observer.yml`, and `actions/checkout` v4.4.0 in `hosted-gate-tests.yml` against v7.0.1 in `apollyon-observer.yml`. VacuaInterval-RiftWardens had `actions/checkout` v4.2.2 and `actions/setup-python` v5.6.0 in three jobs of `godot.yml` against v7.0.1 and v5.3.0 in `audit.yml`. vacua-bridge had `actions/checkout` v4.2.2 in `test.yml` against v4.4.0 in `pre-push-audit.yml`. vacua-site had `actions/checkout` v4.4.0 and `actions/setup-python` v5.6.0 in `pre-push-audit.yml` against v7.0.1 and v5.3.0 in `ci.yml`.

Evidence: run 49721233115 (workflow `workflow checker`, job `check`, step `Check every repository`), commit fa06743. The step reported 10 P24 findings: `VacuaInterval/.github/workflows/ecosystem-lint.yml:31` in job `lint`; `VacuaInterval/.github/workflows/hosted-gate-tests.yml:22` in job `test`; `VacuaInterval-RiftWardens/.github/workflows/godot.yml:21`, `:24`, `:49`, `:52`, `:66` in jobs `gdscript`, `contracts` and `headless`; `vacua-bridge/.github/workflows/test.yml:15` in job `forge`; and `vacua-site/.github/workflows/pre-push-audit.yml:22`, `:27` in job `audit`. Every affected pin was already a full 40-character lowercase SHA with a release comment that matched its SHA, so this was not a tag, branch, short SHA or wrong-release pin. The known causes K-1 to K-11 do not fit: the checker ran, the repositories cloned, and no push raced.

Fixed by: each flagged line was changed to the reference pin already used in that repository's other workflow (`apollyon-observer.yml` for VacuaInterval, `audit.yml` for VacuaInterval-RiftWardens, `pre-push-audit.yml` for vacua-bridge, `ci.yml` for vacua-site), with the matching release comment. Only the flagged lines were edited; P24 was not changed or weakened. One PR per repository (VacuaInterval #78, VacuaInterval-RiftWardens #29, vacua-bridge #7, vacua-site #8) passed every check and was merged.

Did not work: bumping one workflow file did not work; the other workflow kept the old pin.

Guard: P24

Prevention (K-12): every action used in more than one workflow in a repository uses one full lowercase 40-character commit SHA, with the matching release comment, in every copy. When you add or bump an action pin, update every workflow that uses that action in the same change and run `python3 scripts/check_action_pin_agreement.py <repo> --repo-name KingVacua/<repo>` before you push. Never weaken or skip P24 to hide a mixed pin.

## 2026-12-16 - self-check gave every job workflow-level write scopes (K-13) - Orca, VacuaInterval, automations, pre-push-audit

Seen: 2026-12-16

Symptom: `zizmor` reported `error[excessive-permissions]` at workflow level in four repos.

Status: closed.

Cause (K-13): the canonical self-check workflow set `permissions: actions: write` and `contents: write` at workflow level, so both the `check` job and the `keepalive` job inherited both write scopes. The `keepalive` job only runs `.github/self-check/self_check.py keepalive`, commits `.github/keepalive.md` and pushes it; it never calls the Actions API and does not need `actions: write`. A future job added to the workflow would also inherit both write scopes without asking. The same template was copied into four repositories.

Evidence: `zizmor 1.33.1` with `--offline --format plain` reported high-confidence `error[excessive-permissions]` at `.github/workflows/self-check.yml:20-21` in Orca, VacuaInterval, automations and pre-push-audit. Those lines were:

```yaml
permissions:
  actions: write    # re-run, enable and dispatch this repository's own workflows
  contents: write   # commit status/health.json and .github/keepalive.md
```

The canonical template in pre-push-audit `scripts/self_check.py` held the same lines, and the `keepalive` job only called `keepalive` and `git push`. No workflow in the audit had a `pull_request_target` or `workflow_run` trigger, stranger-controlled shell input, a plaintext secret, a self-hosted runner or an unpinned action.

Fixed by: top-level `permissions: {}` now grants nothing by default. The `check` job gets `actions: write` and `contents: write`; the `keepalive` job gets only `contents: write`. The canonical `scripts/self_check.py`, every `.github/self-check/self_check.py` copy and every rendered `.github/workflows/self-check.yml` changed together. One PR per repository (Orca #33, VacuaInterval #80, automations #25, pre-push-audit this PR) passed every check and was merged. No check was weakened; P22 still compares copies and renders byte for byte. The guard is `scripts/check_workflow_permissions.py` (P37): it fails every workflow-level write scope and names the file, line and scope, while job-level write scopes pass.

Did not work: leaving write scopes at workflow level did not work; both jobs inherited them.

Guard: P37

Prevention (K-13): never grant write permissions at workflow level. Set `permissions: {}` at the top and give each job only the scopes its own steps call; when two jobs in one workflow need different scopes, set job-level permissions. Change the canonical self-check template, every repository copy and every rendered workflow in the same change, then run `python3 scripts/check_self_check_drift.py` and `python3 scripts/check_all.py`. Run `python3 scripts/check_workflow_permissions.py <repo-root> --repo-name KingVacua/<repo>` after a workflow permissions change; P37 fails any top-level write scope.

## 2026-12-16 - workflow files had no purpose or state (K-14) - all 18 repos

Seen: 2026-12-16

Symptom: 73 workflows in 17 repos failed with `has no one-line purpose` and `has no state`.

Status: closed.

Cause (K-14): a file in `.github/workflows` could sit in a repository with no marker that says whether it runs, waits on an owner switch, or is parked. The 2026-12-16 audit found four dead workflows and six owner-gated workflows in the 83 files it checked; four dead files were removed, and the 79 current files had no purpose or state line. A reader could not tell live work from a workflow waiting on a switch without opening each file and tracing its triggers.

Evidence: run of `python3 scripts/check_workflow_state.py` on the 18 repository checkouts on 2026-12-16. All 6 workflows in pre-push-audit pass after their purpose and `live` state lines were added. In the other 17 repos, all 73 workflows fail with two findings each: `has no one-line purpose` and `has no state` (146 findings). The check itself ran cleanly, so this was not a crash or a failed clone. The six owner-gated workflows are included in that list of 73.

Fixed by: added `scripts/check_workflow_state.py` (P25) with comment metadata `# Purpose:`, `# State:`, `# Gate:` and `# Bring back:`, plus the visible exempt list `.github/workflow-state-exemptions.txt` (`workflow | reason`; an exemption with no reason or for a missing workflow is a finding). Wired P25 into `scripts/check_all.py` and added its per-repo step to `.github/workflows/check-workflows.yml`; the pre-push-audit workflows, the root `ci-audit.yml` template and the self-check template now declare their purpose and `live` state. No live workflow was changed except for the metadata lines. The other 17 repos were not edited; their list is handed to the owner.

Did not work: opening each workflow by hand did not scale; 73 files still had no purpose or state.

Guard: P25

Prevention (K-14): every workflow file declares a one-line `# Purpose:` and a backed-up `# State:` (live has a trigger other than only `workflow_dispatch`; gated has `# Gate:` naming its switch or secret; parked has `# Bring back:` naming its reason), and any real exception is listed with its reason in `.github/workflow-state-exemptions.txt`; run `python3 scripts/check_workflow_state.py <repo> --repo-name KingVacua/<repo>` before adding or changing a workflow, and never weaken P25 to hide a missing state.

## 2026-12-16 - range-step crons ran once and stopped (K-15) - Orca, VacuaInterval

Seen: 2026-12-16

Symptom: three scheduled workflows ran once after a cron change and then stopped ticking.

Status: closed.

Cause (K-15): three schedules used a range with a step that starts at a non-zero minute or hour: Orca `self-check.yml` had `9-54/15 * * * *` (also in its job guard), Orca `heartbeat.yml` had `13 0-23/6 * * *`, and VacuaInterval `book-vacua-visual-assets.yml` had `22 3-23/6 * * *`. After those expressions reached `main`, GitHub delivered only one scheduled run for each workflow and then stopped ticking, while workflows using explicit minute lists (`9,24,39,54 * * * *`) or the standard wildcard step (`*/6`) kept their scheduled runs. GitHub documents the step operator, but a range-plus-step with an offset is not reliably registered by the scheduler.

Evidence: Orca PR #14 (commit c125959, 2026-12-15 01:06 UTC) changed `13 */6 * * *` to `13 0-23/6 * * *` in `heartbeat.yml` and `9,24,39,54 * * * *` to `9-54/15 * * * *` in `self-check.yml`. API run history on `main` with event `schedule`: `self-check` has one run, 2026-12-15T20:14:36Z (success), and no run after that; `heartbeat` has one run after the change, 2026-12-16T02:21:04Z (success), then none. VacuaInterval schedule-spacing PR #63 (commit 645b6bd, 2026-12-14 18:11 UTC) changed `17 */6 * * *` to `22 3-23/6 * * *`; `book-vacua-visual-assets` has one scheduled run after that change, 2026-12-15T15:30:18Z (success), then none, after weeks of about two scheduled runs a day. The workflow files were on `main` and active; the jobs ran green when they did run, so this was not a failing step, a missing secret, a push race, or a concurrency slot clash. The known causes K-1 to K-14 do not fit: the runs that did start were healthy, and no check or permission failed.

Fixed by: Orca `heartbeat.yml` now uses `13 */6 * * *`; Orca `self-check.yml` now uses `9,24,39,54 * * * *` in both the cron line and the job guard, matching the canonical self-check template and `pre-push-audit/uptime/health-table.json`; VacuaInterval `book-vacua-visual-assets.yml` now uses `22 3,9,15,21 * * *` (the same fire times under explicit hours). The health table entry for the visual audit uses the same explicit cron. PRs Orca #37 (merge 4777242) and VacuaInterval #82 (merge f5ea4fe) passed every check and were merged. No secret was added or guessed, and no check was weakened.

Did not work: waiting for the next tick did not work; each range-step cron ran once and stopped.

Guard: P34

Prevention (K-15): do not use a range-plus-step (`a-b/s`) in the minute or hour part of a GitHub Actions cron (`9-54/15`, `3-23/6`, `0-23/6`). Enumerate the minutes or hours (`9,24,39,54 * * * *`, `3,9,15,21`) or use the standard wildcard step (`*/6`), keep any `github.event.schedule` guard equal to the exact cron string, and confirm new event=`schedule` runs appear on `main` after the merge. P34 checks every workflow cron for this pattern.

## 2026-12-16 - a schedule stopped ticking with no error (K-16) - all scheduled repos

Seen: 2026-12-16

Symptom: a schedule stopped without a failed job or error; the missing run was the only signal.

Status: closed.

Cause (K-16): a schedule can stop getting ticks while every existing run is green and no check reports an error. GitHub's scheduler is best effort: it can delay or skip a run, and K-15 showed three workflows stop after one tick because of a range-step cron. A repository with `schedule:` triggers still has no error to read when the next tick never arrives; the missing run is the only signal, and only if someone looks for it. On 2026-12-16 the audit found 18 scheduled workflows across four repos: Orca (2), VacuaInterval (9), automations (3) and pre-push-audit (4). All 18 have `workflow_dispatch`, and each of the four repos has a `self-check.yml` to re-enable or re-run quiet workflows, but the self-check itself also depends on the scheduler; only Orca documents an outside timer fallback in `Orca/docs/SELF-CHECK-TIMER.md`.

Evidence: the 2026-12-16 schedule audit and K-15. A stale schedule looks like a successful old completed run followed by no new run, with no failed job, no permission error and no workflow log after the last tick. P26 checks the newest completed run for each scheduled workflow against twice its cron period, using one GitHub API call per workflow. The fake-client tests cover fresh, stale with its age, unknown with its plain line, no schedules, no token, and the rate limit path.

Fixed by: added `scripts/check_schedule_freshness.py` (rule P26). It reads every workflow with an `on.schedule` trigger, works out the expected period from its cron, and marks the newest completed run on `main` as `fresh` when it is inside two periods, `stale` when it is older than two periods (the finding names the age), or `unknown` when the API cannot answer (one plain line names the workflow and reason). Only `stale` fails the check; an `unknown` that came from a failed API call when a token was available is also a finding. It reads the existing `GH_TOKEN` environment, skips the API part with a plain line when it is absent, makes one API call per workflow with no pagination, and stops with a clear line when the rate limit is hit. Wired P26 into `scripts/check_all.py` and the nightly checker loop; pushes and manual runs pass `--skip-p26` so only the nightly schedule makes the calls. Added unit tests and the plain-words docs paragraph. No secret was added and no existing check was weakened.

Did not work: waiting for a red run did not work because a stopped schedule has no error.

Guard: P26

Prevention (K-16): every scheduled workflow is checked nightly by P26 against twice its cron period, and a stale workflow is named with its age before it costs a day. The fallback plan is: every scheduled workflow keeps `workflow_dispatch` so it can be dispatched by hand; each scheduled repo keeps its self-check for re-enabling and re-running quiet workflows, while knowing the self-check also needs scheduler ticks; and a critical schedule gets an outside timer (Orca's documented cron-job.org timer is the pattern) when GitHub's scheduler cannot be trusted. When P26 reports stale, dispatch the workflow by hand first, then look for the cause in its cron line or its permissions; never weaken P26 to hide a schedule that stopped ticking.

## 2026-12-16 - a missed schedule waited for the next self-check tick (K-17) - Orca, VacuaInterval, automations, pre-push-audit

Seen: 2026-12-16

Symptom: a quiet scheduled workflow waited for the next self-check tick, and a stopped self-check could not heal it.

Status: closed.

Cause (K-17): the self-check workflow re-ran failed runs and re-enabled workflows GitHub disabled, but it only acted when the scheduler delivered a tick to the self-check itself. A scheduled workflow that went quiet stayed quiet until the next self-check tick, and if GitHub stopped sending ticks to the self-check, no workflow in the repository dispatched the quiet schedule. The only fallback was an outside cron-job.org timer for Orca, which needs a token kept outside GitHub and manual setup by the owner. The 2026-12-16 audit also found that only four repositories have a self-check workflow on `main`: Orca, VacuaInterval, automations and pre-push-audit; `vacua-bridge`, `Stocks-Financial` and `VacuaInterval-Canon` have no self-check files, and no `KingVacua/vsc` repository exists under the account.

Evidence: the 2026-12-16 self-check workflows in the four repositories call only `.github/self-check/self_check.py run`, which reads the newest runs and heals failures, disabled workflows and late runs after a tick arrives. `Orca/docs/SELF-CHECK-TIMER.md` described the cron-job.org timer as required, with a separate fine-grained token. P22 compared `.github/self-check/self_check.py` copies and the rendered `.github/workflows/self-check.yml`, but no check compared a heal script.

Fixed by: added `scripts/heal_missed_schedules.py` as the canonical script and copied it to `.github/self-check/heal_missed_schedules.py` in every repository with a self-check. On a scheduled run only, it lists the workflows with a `schedule` trigger, reads the newest completed run of each with the repository's own `GITHUB_TOKEN`, and dispatches the workflow by file name with `workflow_dispatch` when that run is older than twice the cron period. It skips the workflow it is running in, acts at most once per workflow per run, never loops, and does nothing for a fresh workflow. It records a 60-minute cooldown in `status/heal.json` and the same day key used by `self_check.py`, so a delayed scheduler or the older heal step cannot dispatch the workflow twice. The step runs before the existing self-check step in the `check` job, which already holds `actions: write`; top-level `permissions: {}` stays unchanged, the keepalive job keeps only `contents: write`, and no new secret is used. A missing token, a dispatch error or the API rate limit prints one clear line and exits 0. P22 now also compares `.github/self-check/heal_missed_schedules.py` with the canonical heal script byte for byte. `Orca/docs/SELF-CHECK-TIMER.md` now calls the outside timer optional and names the self-heal as the first line of defence. Added fake-client tests for fresh, stale, two stale workflows, the running workflow, cooldown, dispatch error, rate limit, missing token and scheduled-only runs.

Did not work: waiting for the next self-check tick did not work when the self-check itself stopped ticking.

Guard: P22

Prevention (K-17): every self-check repository carries the same `.github/self-check/heal_missed_schedules.py` as `KingVacua/pre-push-audit/scripts/heal_missed_schedules.py`, wired into the `check` job before `self_check.py` with existing `actions: write` on that job only and no new secret. A scheduled workflow older than twice its cron period is dispatched by its own repository; never dispatch the running workflow, never dispatch more than once per workflow per run, keep the cooldown, and never fail the self-check when the token cannot dispatch. When the self-check itself stops ticking, the outside timer remains an optional last resort, not the first line of defence.

## 2026-12-16 - weekly audit passed a top-level option after the subcommand (K-18) - pre-push-audit

Seen: 2026-12-16

Symptom: the weekly audit failed in under one second with `achievements.py: error: unrecognized arguments: --contract contract/contract.json`.

Status: closed.

Cause (K-18): the `Calculate repository achievements` step in `.github/workflows/weekly-audit.yml` ran `python3 scripts/achievements.py report clones --contract contract/contract.json --out status/achievements.json --markdown reports/achievements.md`. In `scripts/achievements.py`, `--contract` is defined on the top-level parser, before the `report` subcommand. `argparse` only accepts a top-level option before its subcommand, so the command exited 2 in under one second with `achievements.py: error: unrecognized arguments: --contract contract/contract.json` before it scored any repository.

Evidence: run 49744294406, job 153240133206, step `Calculate repository achievements`, commit f00802304717a825e357734a86e8029c431c76d3. The job step list shows the achievements step failed after one second with exit code 2 and the later steps were skipped. Running the same command and the same script locally from that commit produces the exact argparse error. The report commit is not the cause: `scripts/achievements.py` never reads git metadata (no `git log`, author, email or commit body), and f008023 changed only `status/ecosystem-report.md` and `status/ecosystem-report.json`. The last successful weekly-audit run (49579130396, 2026-12-15 15:41 UTC, commit c5278802) ran before commit e8580d added the achievements step (2026-12-15 21:47 America/Chicago, 03:47 UTC on 2026-12-16); the step had never passed on any commit, so the bot commit was only the newest head when the first post-change run started. Other possible causes checked: (1) an unreadable bot author or email; (2) an empty commit body or a git-log line parsed as a person; (3) an achievement catalog or contract error. Evidence rules out all three: the script has no git metadata reader, the catalog is valid, and the failing command is deterministic on argument order.

Decision: the report commit must not trigger the weekly audit; `.github/workflows/weekly-audit.yml` has no `push` trigger (only `schedule` and `workflow_dispatch`), so no path filter and no bot skip were added.

Fixed by: `scripts/achievements.py` now accepts `--contract` on the `report` subcommand with `default=argparse.SUPPRESS`, so both `--contract ... report ...` and the workflow form `report ... --contract ...` work. Added a regression test in `tests/test_achievements.py` that makes a git commit with the exact failing identity `ecosystem-report <ecosystem-report@invalid>` and runs the report with the exact workflow argument order. The guard is `scripts/check_workflow_arguments.py` (P38): it reads every `.github/workflows/*.yml` `run:` command that calls a script under `scripts/` with `python3`, reads that script's argparse parser, and fails with the file, line and command when argparse would reject an option, subcommand or positional.

Did not work: blaming the bot commit or its author did not work; the failure was an `argparse` option order error.

Guard: P38

Prevention (K-18): test every workflow command in the exact argument order the workflow uses. Put a shared parser option before its subcommand, or accept it on the subcommand with `default=argparse.SUPPRESS` when it also sits on the top-level parser. Reproduce the failing command before blaming a commit author: a deterministic exit 2 from `argparse` is a command bug, not a bot identity. Run `python3 scripts/check_workflow_arguments.py <repo-root> --repo-name KingVacua/<repo>` after changing a workflow command that calls a script; P38 fails a top-level option after its subcommand, an unknown option, a missing value or required argument, extra positionals, and an unknown subcommand.

## 2026-12-16 - freshness lane failed on a registry baseline drift (K-19) - VacuaInterval

Seen: 2026-12-16

Symptom: the freshness lane printed `## freshness: FAIL` for two different registry failures.

Status: closed.

Cause (K-19): the `Run lane and write structured evidence` step prints only the lane summary `## freshness: FAIL` and the failing test name `TEST_NOT_PASS:test_checkout_tree_freshness`. Two different registry failures produced the same summary. At commit `98871aa`, `refresh_registry.diff()` returned `new` as a dict, but `hint()` called `new.items()` while `test_checkout_tree_freshness` passed `report['added_sources']` as a list. That raised `AttributeError: 'list' object has no attribute 'items'`. At commit `4e36db8`, `projects/BOOK-VACUA/BLACK-ARMY-AND-VHAEROK-ADDENDUM-20261121.md` was an unregistered new in-scope source, so the test got `REASSESSMENT_REQUIRED` instead of `CURRENT_WITHIN_DECLARED_SCOPE`.

Evidence: run 49028306695, job 150806005207, commit `98871aa5533d38b2fa7763938862d767122f1691`, step `Run lane and write structured evidence`. The job log shows `## freshness: FAIL`, `Stages: {"tests": "FAIL", "review_checkpoint": "PASS"}` and `TEST_NOT_PASS:test_checkout_tree_freshness`. The same signature covers run 46113600946, job 140882352820, commit `4e36db8a4c9ade6d48c1c05f1d8aaefb83208c79`, where the stages also show `review_checkpoint: FAIL`. Before this change, the learner picked the echoed `shell: /usr/bin/bash --noprofile --norc -e -o pipefail {0}` line because it contained `pipefail`. The filter now skips that line and picks `## freshness: FAIL`. The local reproduction of `test_checkout_tree_freshness` at `98871aa` prints `AttributeError: 'list' object has no attribute 'items'`; at `4e36db8` it prints `AssertionError: 'REASSESSMENT_REQUIRED' != 'CURRENT_WITHIN_DECLARED_SCOPE'` with `added_sources` naming the Black Army addendum.

Fixed by: in VacuaInterval, commit `b3c2ef0` makes `refresh_registry.hint()` accept either a dict or a list of new paths, and commit `e73144d` registers `projects/BOOK-VACUA/BLACK-ARMY-AND-VHAEROK-ADDENDUM-20261121.md` in `projects/BOOK-VACUA/adaptive/review_watch/registry.json` and updates the checkpoint. VacuaInterval PR #85 (`e44d1b5`) also makes `refresh_registry.py --check` compare the tree at `source_commit` with the registered sources, and adds `test_stale_source_commit_fails_even_when_sources_match_head` to `test_refresh_registry.py`. The automated guard runs in `.github/workflows/book-vacua-registry-baseline.yml` on pushes that touch BOOK-VACUA.

Did not work: calling the failure a test bug did not work; both registry failures printed the same freshness summary.

Guard: P33

Prevention (K-19): in VacuaInterval, before pushing a change to `projects/BOOK-VACUA/adaptive/review_watch/refresh_registry.py` or to an in-scope source under `projects/BOOK-VACUA/`, run `python3 projects/BOOK-VACUA/adaptive/review_watch/refresh_registry.py --check` and `python3 -m unittest discover -s projects/BOOK-VACUA/adaptive/review_watch -p 'test_review_watch_integration.py'`; register every new in-scope source in `registry.json` in the same commit, and keep `hint()` compatible with both a dict and a list of new paths. Keep the cross-repo guard in `.github/workflows/book-vacua-registry-baseline.yml` and `test_refresh_registry.py`.

## 2026-12-16 - customer tests assumed the live folder held only the example (K-20) - pre-push-audit

Seen: 2026-12-16

Symptom: the workflow checker failed at `Test the checker` with 2 failures of 461 after the first real customer folder landed.

Status: closed.

Cause (K-20): `tests/test_customer_status.py` and `tests/test_ecosystem_report.py` read the live `customers/` folder and assumed it held only `EXAMPLE-owner-repo`. Commit `0955444` added `customers/KingVacua-pre-push-audit/`, so `test_example_customer_parses` saw two folders and `test_example_customer_is_not_listed` saw one real customer. The customer scripts were correct; the tests depended on live data.

Evidence: workflow checker run 49821358993 on commit `0955444`, step `Test the checker` (`python3 -m unittest discover -s tests -v`), failed 2 of 461 tests. Local run on `0955444` gave `Lists differ: ['EXAMPLE-owner-repo', 'KingVacua-pre-push-audit'] != ['EXAMPLE-owner-repo']` in `test_example_customer_parses` and a non-empty customer list in `test_example_customer_is_not_listed`.

Fixed by: both tests now build a temporary `customers/` folder with a copy of `EXAMPLE-owner-repo` and no live customer data. `test_customer_status.py` also checks that `customer_status.py` skips the example folder in status output and `--strict` count. `scripts/customer_status.py` now filters `EXAMPLE-` folders from status output and errors. `tests/test_ecosystem_report.py` now always passes a temporary `--customers-dir`, so its other tests no longer read the live folder through the default. `scripts/check_test_customers.py` (P28) now fails any test under `tests/` that reads the live `customers/` folder or a real customer folder; `tests/test_check_test_customers.py` proves a bad test fails and a temp-folder test passes.

Did not work: changing the tests to look up the example by name still read live customer data and would fail again when another customer folder landed.

Guard: P28

Prevention (K-20): tests must not read the live `customers/` folder. Build a temporary folder with the example copy or a small fixture, and keep the `EXAMPLE-` folder out of customer counts, status output and strict overdue checks. P28 checks every test file under `tests/` for the live `customers/` path and fails with K-20; only `customers/EXAMPLE-owner-repo` and temp folders are allowed. Run `python3 -m unittest discover -s tests -q` before and after adding a customer folder.

## 2026-12-16 - CI cause entries were unchecked and had no guard list (K-21) - pre-push-audit

Seen: 2026-12-16

Symptom: CI cause entries could miss fields, use open text for status, and have no named guard.

Status: closed.

Cause (K-21): `plans/knowledge/ci-causes.md` had no checker. Entries used different labels (`Fix`, `Rule`, `Status`) and many omitted `Seen`, `Symptom`, `Did not work`, `Prevention` and `Status`. The P rule list lived only in `README.md`, and no check compared each K entry with a P rule or a manual reason. The next rule to build was not listed anywhere.

Evidence: the 17 entries in `plans/knowledge/ci-causes.md` and the P1 to P26 table in `README.md` on commit `0955444`. Only K-1 to K-4, K-7 and K-8 had a `Status` line; entries K-9 to K-19 had no `Status` line; no entry named a guard or a manual reason.

Fixed by: added `scripts/knowledge_check.py` (rule P27) with tests; added the eight required fields and a `Guard` line to every K entry; added the P27 row to `README.md`; wired the check into `.github/workflows/check-workflows.yml` and `docs/OPERATIONS.md`; wrote `reports/no-automated-guard.md`; and changed `scripts/learn_causes.py` to draft complete entries that pass the check.

Did not work: no check existed before, so adding fields alone let entries drift back.

Guard: P27

Prevention (K-21): run `python3 scripts/knowledge_check.py` after every change to `plans/knowledge/ci-causes.md` or `README.md`. Every K entry must have `Seen`, `Symptom`, `Cause`, `Evidence`, `Fixed by`, `Did not work`, `Prevention` and `Status` (open or closed); every entry names a P rule or `manual` with a one-line reason; the P list has no gaps or duplicates; keep `reports/no-automated-guard.md` current with `--write-report`. Never weaken P27 to hide a missing field.

## 2026-12-17 - customer watch docs could drift from the workflow and report script (K-22) - pre-push-audit

Seen: 2026-12-17

Symptom: docs could stop naming the customers-watch workflow or report script without failing a check.

Status: closed.

Cause (K-22): at commit `cd90c46`, `docs/OPERATIONS.md` named `.github/workflows/customers-watch.yml` but not `scripts/customers_watch.py`, `docs/SERVICE-RUNBOOK.md` named only `customers watch`, and `scripts/operations_check.py` checked only tokens the page already held. A missing script reference or a workflow that stopped calling the report script would not fail the check.

Evidence: at commit `cd90c46`, `docs/OPERATIONS.md` had one row for `.github/workflows/customers-watch.yml` with no `scripts/customers_watch.py`; `docs/SERVICE-RUNBOOK.md` named `customers watch` without either path; `.github/workflows/customers-watch.yml` ran `python3 scripts/customers_watch.py --customers-dir customers`; `scripts/operations_check.py` had no required reference for either path.

Fixed by: `scripts/operations_check.py` now requires `.github/workflows/customers-watch.yml` and `scripts/customers_watch.py` when either file exists, checks that the workflow calls the report script, and checks that both paths appear in `docs/OPERATIONS.md` and `docs/SERVICE-RUNBOOK.md` when the runbook exists. Updated both docs; added focused tests in `tests/test_operations.py`.

Did not work: relying on manual review and the scheduled-workflow list did not check the script path or the workflow command.

Guard: P30

Prevention (K-22): keep `.github/workflows/customers-watch.yml` and `scripts/customers_watch.py` named in `docs/OPERATIONS.md` and `docs/SERVICE-RUNBOOK.md`, and keep the workflow calling the report script. Run `python3 scripts/operations_check.py` after changing the workflow, script, or docs; never remove the required-reference checks.

## 2026-12-17 - monthly customer report had no payment ask or ready-to-send mail body (K-23) - pre-push-audit

Seen: 2026-12-17

Symptom: a new monthly report had findings but no Payment line and no ready-to-send mail body for the customer.

Status: closed.

Cause (K-23): `scripts/customers_watch.py` wrote only the Markdown report and JSON data. The $19.77 monthly price lived in other customer scripts, not in the monthly report writer, so the payment ask and the customer mail had to be written by hand each month.

Evidence: at commit `7bc07a9`, `scripts/customers_watch.py` wrote only `<YYYY-MM>.md` and `<YYYY-MM>.json`, `docs/CUSTOMER-RULES.md` had no payment section, and `tests/test_customers_watch.py` expected only those two files.

Fixed by: `scripts/customers_watch.py` now defines one `MONTHLY_PRICE` constant, adds a plain `Payment:` line to each new monthly report, and writes `customers/<owner>-<repo>/reports/<YYYY-MM>-mail.txt` next to the report. The workflow still sends no mail and takes no money. Updated `docs/CUSTOMER-RULES.md`, `docs/SERVICE-RUNBOOK.md`, `docs/OPERATIONS.md`, and the tests.

Did not work: leaving the payment ask to hand-written mail let a report go out without the amount due and required the owner to repeat the same message each month.

Guard: P31

Prevention (K-23): keep `MONTHLY_PRICE` as the one price constant in `scripts/customers_watch.py`, keep the Payment line in the Markdown report and the amount due in the `-mail.txt` body, and run `python3 -m unittest discover -s tests -q` after changing the report writer. Never drop the payment line or send mail from the workflow.

## 2026-12-17 - monthly payment reminder had no owner issue (K-24) - pre-push-audit

Seen: 2026-12-17

Symptom: the monthly reports carried the payment ask, but nothing reminded the owner each month to collect.

Status: closed.

Cause (K-24): after K-23, `scripts/customers_watch.py` wrote the Payment line and mail body, but no workflow opened a monthly owner reminder. The owner had to remember to check every customer folder and collect the $19.77 payment by hand.

Evidence: at commit `ea65320`, `.github/workflows/customers-watch.yml` wrote reports and mail bodies only, `docs/SERVICE-RUNBOOK.md` told the owner to send mail and collect payment by hand, and no workflow opened a monthly issue assigned to KingVacua.

Fixed by: added `scripts/owner_dues.py` and `.github/workflows/owner-dues.yml`. The workflow runs by hand and on day 1 at 07:45 UTC, after customers-watch. It lists every real customer folder except `EXAMPLE-`, opens one issue for the month assigned to KingVacua, and lists each folder, the amount due from `MONTHLY_PRICE`, the total due, and the mail body path to send with the payment link. It also adds one short line per customer that owes from earlier months, naming those months and the total owed, plus the overall total owed by everyone, while the price, amount due line and mail body stay unchanged. Earlier months count when they are before the reference month, the customer folder was active that month, a monthly report exists and no payment is recorded; the reference month is never counted as late. `money_summary` and `owner_dues` both use the shared arrears helper in `scripts/payment_ledger.py`. If the issue already exists, it opens no second one. It sends no mail and takes no money. Updated `docs/SERVICE-RUNBOOK.md`, `docs/OPERATIONS.md`, `README.md`, and the generated runbook.

Did not work: relying on the owner to remember the monthly collection left no tracked reminder and no total due.

Guard: P32

Prevention (K-24): keep `scripts/owner_dues.py` and `.github/workflows/owner-dues.yml` on day 1 after customers-watch, keep one issue per month assigned to KingVacua, keep the amount due from `MONTHLY_PRICE`, and keep the earlier-month arrears line per customer plus the overall total owed. Run `python3 -m unittest discover -s tests -q` after changing the reminder. Never open a second issue for the same month, count the reference month as late, send mail, or take money.

## 2026-12-17 - workflow shell expanded untrusted event text inline (K-25) - pre-push-audit

Seen: 2026-12-17

Symptom: a `run:` block could expand issue, comment, pull request or branch text inline and let that text inject shell commands.

Status: closed.

Cause (K-25): GitHub substitutes `${{ ... }}` expressions into a `run:` script before the shell reads it. An expression such as `${{ github.event.issue.body }}`, `${{ github.event.issue.title }}`, `${{ github.event.comment.body }}` or `${{ github.head_ref }}` brings stranger-controlled text into the shell, where quotes, newlines or command substitutions can run commands. The workflow checker had rules P1 to P35 for workflow structure and other checks, and the K-18 regression test covered one command, but no rule scanned every `run:` block for these inline event expansions.

Evidence: on 2026-12-17 `scripts/check_workflows.py` and `scripts/hardening_rules.py` had no rule for event fields in `run:` blocks. A scan of this repo's 15 workflows and the 18 contract checkouts found only `github.repository` and `github.token` inside `run:` blocks; no live unsafe use was found. The new P36 checker reports 0 findings on this repo and on the contract repos it can read.

Fixed by: added `scripts/check_workflow_commands.py` (rule P36). It reads every `.github/workflows/*.yml` file, finds any `${{ ... }}` expansion of an untrusted event field inside a `run:` line, and reports the file, line and field name. The safe pattern is a value passed through an `env:` variable and used as `"$VAR"` in the shell. A true exception must be written in `.github/workflow-command-allowlist.txt` as `<file> | <field> | <reason>`; an entry without all three parts, or one that matches nothing, fails the check. `--clones DIR` also checks the contract repos with readable checkouts. Wired P36 into `scripts/check_all.py`, added an explicit step to `.github/workflows/check-workflows.yml`, and added `tests/test_workflow_commands.py` with a test for each untrusted field, the env pattern, a workflow with no run steps and a stale allowlist entry.

Did not work: one regression test for a known workflow command did not scan every `run:` block, so inline event text in another workflow could inject shell commands.

Guard: P36

Prevention (K-25): never put `${{ ... }}` around untrusted GitHub event text inline in a `run:` block. Put the value in an `env:` variable and use `"$VAR"` in the shell. Run `python3 scripts/check_workflow_commands.py <repo-root> --repo-name KingVacua/<repo>` after workflow changes, and use `--clones <dir>` to scan the listed checkouts. A true exception needs one line in `.github/workflow-command-allowlist.txt` (`file | field | reason`); remove any entry that no longer matches. Never weaken P36 to hide an inline expansion.

## 2026-12-17 - dues issue pointed at a missing mail body (K-26) - pre-push-audit

Seen: 2026-12-17

Symptom: issue #89 for 2026-12 pointed the owner at `customers/KingVacua-pre-push-audit/reports/2026-12-mail.txt`, and that file did not exist.

Status: closed.

Cause (K-26): `customers/KingVacua-pre-push-audit/reports/2026-12.md` was written on 2026-12-16 before customers-watch wrote mail bodies (K-23). The owner-dues workflow then opened issue #89 and listed the mail body path without checking that the file exists, so the path returned 404. `scripts/owner_dues.py` checked no mail body file before naming one.

Evidence: issue #89 `Collect $19.77 from each customer for 2026-12`; `customers/KingVacua-pre-push-audit/reports/2026-12.md` existed with date 2026-12-16, and `customers/KingVacua-pre-push-audit/reports/2026-12-mail.txt` was absent. The issue body named the missing path.

Fixed by: added `customers/KingVacua-pre-push-audit/reports/2026-12-mail.txt` in the exact `render_mail` format with `Amount due for 2026-12: $19.77 a month.` and the payment-link placeholder. `scripts/owner_dues.py` now checks each customer's `reports/<YYYY-MM>-mail.txt` and lists every missing one under a plain `Mail body missing: <path>` line in the issue body. `scripts/operations_check.py` (rule P35) now fails when any customer report has no matching mail body or the due line is missing. Added tests for the missing-mail line, the present-mail case, and the shipped 2026-12 mail body.

Did not work: adding only the missing file would leave the next pre-K-23 report with the same 404, and naming a path without checking it lets the issue point at nothing.

Guard: P35

Prevention (K-26): a dues issue must never point at a mail body that may not exist. When you add a monthly report for an existing customer, generate the matching `customers/<owner>-<repo>/reports/<YYYY-MM>-mail.txt` in the same change, with the due line `Amount due for <YYYY-MM>: $19.77 a month.` from `MONTHLY_PRICE`; generate mail bodies for existing reports too when they are missing. `scripts/owner_dues.py` lists every missing mail body under `Mail body missing: <path>`, and `scripts/operations_check.py` checks every report/mail pair. Run `python3 -m unittest discover -s tests -q` and `python3 scripts/operations_check.py` after changing customer reports or owner dues.

## 2026-12-17 - GitHub billing block stopped every job before it started (K-27) - VacuaInterval, Orca, automations, kalshi-trading-bot

Seen: 2026-12-12 to 2026-12-14; again 2027-01-01

Symptom: jobs showed red with no step logs and the annotation `The job was not started because recent account payments have failed or your spending limit needs to be increased. Please check the 'Billing & plans' section in your settings`.

Status: open.

Cause (K-27): the GitHub account billing or spending limit blocked job start for 260 runs from 2026-12-12T22:02:40Z to 2026-12-14T09:04:20Z, and again on 2027-01-01. No workflow step executed, so no repository change could affect it. The first block was in VacuaInterval (245), Orca (10) and automations (5); the 2027-01-01 recurrence was in private KingVacua/kalshi-trading-bot.

Evidence: 260 of the 398 failed runs in the 2026-12-03 to 2026-12-17 window had that exact annotation. The first was run 49031910553 (VacuaInterval, workflow `BOOK-VACUA coordinated CI`); the last was run 49250318340 (automations, workflow `probe`); Orca run 49106676657 (workflow `Apollyon heartbeat`, job `pulse`) had the same annotation. All 260 annotations were checked from the run summary; no job log exists because the jobs never started. On 2027-01-01, kalshi-trading-bot workflow `Kalshi bot scan` run 53155484236 on main commit 6e8b81b had no steps on jobs `scan` and `queue_next`; both annotations said `The job was not started because recent account payments have failed or your spending limit needs to be increased`. Attempt 2 failed the same way. The commit changed only `journal.db` and `report_2027-01-01.json`, and the workflow YAML parsed cleanly, so code, secrets and market data were not the cause.

Fixed by: the owner restored GitHub Actions billing after the 2026-12-14 block. The 2027-01-01 recurrence is still open until the owner restores billing and the spending limit. No repository commit is involved.

Did not work: rerunning the workflows or editing workflow files did not work while the account block was active; every job stopped before it started. On 2027-01-01 a second attempt at run 53155484236 also stopped before any step ran.

Guard: manual - waits on Jermont to fix the GitHub Actions billing or spending limit; it is outside the repository.

Prevention (K-27): when a job fails before start with this annotation, check GitHub Settings -> Billing & plans first, fix payment or the spending limit, and rerun after it clears. If there are no step logs and the annotation names billing, do not open a code PR, do not edit the workflow and do not treat a rerun as a code test; the cause is outside the repository. Before adding more scheduled workflows, confirm the payment method and Actions spending limit are active.

## 2026-12-17 - malformed workflow YAML on main stopped every job (K-28) - VacuaInterval, pre-push-audit

Seen: 2026-12-12 to 2026-12-14

Symptom: the workflow run failed with no jobs; the annotation said `You have an error in your yaml syntax on line 4` or `(Line: 3, Col: 1): Required property is missing: jobs`.

Status: closed.

Cause (K-28): VacuaInterval `.github/workflows/self-hosted-probe.yml` had a second header line that was not marked as a comment, so line 4 did not parse. pre-push-audit `.github/workflows/check-workflows.yml` was truncated before its `jobs:` mapping. Actions rejected each file before it created a job, so there was no job log.

Evidence: VacuaInterval runs 49042577286 (commit 1cefcc2, 2026-12-12T23:52:58Z) and 49042605589 (commit bd78c50, 2026-12-12T23:53:16Z), workflow `.github/workflows/self-hosted-probe.yml`, annotation `You have an error in your yaml syntax on line 4`, jobs empty. pre-push-audit run 49345550962 (commit b76df88, 2026-12-14T17:16:23Z), workflow `.github/workflows/check-workflows.yml`, annotation `(Line: 3, Col: 1): Required property is missing: jobs`, jobs empty. The known causes K-1 to K-27 did not fit because no job or step ran.

Fixed by: VacuaInterval commit 40379b8fab09545ed161cc93bb8c54a6b3f400e8 fixed the probe header; pre-push-audit commit 594fc20a3b34ea9f2b80c29038684abbcc3e2f1c restored `check-workflows.yml` after the truncated commit. Added `scripts/check_workflow_yaml.py` (P43) with tests, wired into `scripts/check_all.py` and the nightly `.github/workflows/check-workflows.yml`; it reports 0 findings on this repository and all 18 contract clones.

Did not work: rerunning the workflow did not work while Actions rejected the YAML.

Guard: P43

Prevention (K-28): check every workflow file as YAML before push: a valid top-level mapping, an `on:` trigger and a non-empty `jobs:` mapping. Run `python3 scripts/check_workflow_yaml.py <repo-root> --repo-name KingVacua/<repo>` after changing a workflow file, or add `--clones` for the contract checkouts; P43 fails a stray column-1 line, a missing `on:` trigger or a missing `jobs:` mapping and names the file and line. Never commit a truncated workflow or uncomment text outside a key context.

## 2026-12-17 - sh step used the bash-only pipefail option (K-29) - VacuaInterval-RiftWardens

Seen: 2026-12-14

Status: closed.

Symptom: the `godot` workflow failed in the `headless` job with `/__w/_temp/...sh: 1: set: Illegal option -o pipefail` and exit 2.

Cause (K-29): the headless step ran under the default `sh` shell and began with `set -o pipefail`. `pipefail` is bash-only, so the shell rejected it before Godot ran. Seven `godot` runs failed with this line on 2026-12-14: 49243706971, 49243999008, 49244492378, 49244972442, 49248891563, 49250120965 and 49253450552. The first five also failed `gdscript` format checks on old commits, which commit 3b4c66e fixed.

Evidence: run 49243706971, job `headless`, step `Load project headless`, commit 95fdcbc, log line `/__w/_temp/0a4e27b9-3c8a-4572-9266-1905b73608b6.sh: 1: set: Illegal option -o pipefail` and `Process completed with exit code 2.`. Run 49253450552, job `headless`, step `Fail on script errors`, commit ee0c615, the same line and exit 2. Commits 677a150 fixed the shell, a69e817 regressed it, and 9980fa93f365ea0f02d66c58341701d5381115ec fixed it by setting `shell: bash`.

Fixed by: commit 9980fa93f365ea0f02d66c58341701d5381115ec added `shell: bash` on the headless step. Added `scripts/check_workflow_shell.py` (P44) with tests, wired into `scripts/check_all.py` and the nightly `.github/workflows/check-workflows.yml`; it reports 0 findings on this repository and all 18 contract clones.

Did not work: renaming the step or rerunning did not work because `sh` rejected `pipefail` before the script ran.

Guard: P44

Prevention (K-29): a step that uses `pipefail` must run with `shell: bash`, set on the step or job; do not rely on a container job's default `sh`. Run `python3 scripts/check_workflow_shell.py <repo-root> --repo-name KingVacua/<repo>` after adding a container job or a `shell: sh` step, or add `--clones`; P44 fails a `sh` step that uses `set` with `pipefail` and names the file, line, job and step. Never remove `shell: bash` while `pipefail` stays.

## 2026-12-17 - public GitHub API rate limit blocked GraphicNovel canon fetch (K-30) - VacuaInterval-GraphicNovel

Seen: 2026-12-16

Status: closed.

Symptom: the `ci` workflow failed in the `checks` job at step `Canon reference checks` with `Error: canon source cannot be reached: HTTP 403`.

Cause (K-30): the canon check fetched the public canon archive through an unauthenticated GitHub API endpoint, so the shared runner IP hit the public API rate limit and got HTTP 403. It was not a missing or private source.

Evidence: run 49729381196, workflow `ci`, job `checks`, step `Canon reference checks`, commit 2c19d19d565a7cadaa3420131ef0b12a5f638c83, 2026-12-16T05:47:59Z; log line `Error: canon source cannot be reached: HTTP 403`. Commit ee773125e27cbff2ec88c3668273751b1b8429c0 (`Fetch canon archive directly to avoid GitHub API rate limit`, PR #16 merge 9f8c6a1ba01d31d2848c84f3671d1bf0d6b174ab) changed the fetch to a direct archive download at 05:50:40Z.

Fixed by: commit ee773125e27cbff2ec88c3668273751b1b8429c0 and PR #16 fetch the canon archive directly instead of using the rate-limited API. Added `scripts/quota_failure.py` (the shared K-30 classifier) and wired it into `find_live_breaks.py`, `learn_causes.py`, `open_repeat_issues.py` and `ecosystem_report.py`: a failed log is marked quota only when its failure line is a GitHub rate-limit message (HTTP 403 or 429 with a rate limit, secondary rate limit, or `API rate limit exceeded`), while test/build failures and logs without that failure line stay real. Live-break and repeat-failure detection skip quota runs with one plain line; the weekly and learned-causes reports list a separate quota count. Tests cover each message, test/build exclusions, a live-break skip, report separation and a self-break case.

Did not work: retrying at the same time or increasing the timeout did not work; the shared API quota still returned 403.

Guard: manual - the shared classifier now marks quota failures and keeps them out of live-break and repeat detection and separate in reports, but only a real token or a runner with its own quota removes the public API limit entirely; a live tokenless fetch from a shared runner still depends on the runner IP.

Prevention (K-30): fetch public canon source from `github.com/<owner>/<repo>/archive/...` or a raw URL, not an unauthenticated `api.github.com` contents endpoint. If a token is needed, read it from env and never log it. On HTTP 403, check the rate-limit headers and wait or fall back; do not report the source as missing. Run the canon check from a runner with no token before merging. The failed-run readers use `scripts/quota_failure.py`; do not mark a test or build error that mentions the API as quota, and do not use it to excuse a failure that does not show a rate-limit failure line. The classifier makes a quota failure harmless in live-break and repeat reports; it does not remove the limit. Only a real token or a runner with its own quota removes the limit entirely.

## 2026-12-17 - writer workflow used cancel-in-progress true (K-31) - VacuaInterval-GraphicNovel, vacua-prompt-library

Seen: 2026-12-16

Status: closed.

Symptom: the `workflow checker` failed in `Check every repository` with P13: `cancel-in-progress: true applies to a workflow whose job writes. A cancelled write can leave a half-done commit. Use false.`

Cause (K-31): GraphicNovel `.github/workflows/status.yml:22` and vacua-prompt-library `.github/workflows/ci.yml:14` set `cancel-in-progress: true` while a job writes. P13 already guarded this rule; four checker runs caught the two files.

Evidence: runs 49748869098 (commit 071635f, 2026-12-16T07:59:56Z) and 49752124036 (commit 7f8766f, 08:19:39Z) report `KingVacua/VacuaInterval-GraphicNovel/.github/workflows/status.yml:22: P13 ...`; runs 49766609487 (commit 6f1e447, 09:41:37Z) and 49767545196 (commit 546edba, 09:46:43Z) report `KingVacua/vacua-prompt-library/.github/workflows/ci.yml:14: P13 ...`.

Fixed by: GraphicNovel commit 2186b0e6dba6004ebe5aa1b15599949cef96e8a1 set `cancel-in-progress: false` on `status.yml`; vacua-prompt-library commit cd46200dbb9f4da0e51a6c1649ee8cbfe69b5fa2 set `cancel-in-progress: false` on `ci.yml`. P13 was not changed.

Did not work: rerunning the checker did not work while the two workflows kept `cancel-in-progress: true`.

Guard: P13

Prevention (K-31): a workflow whose job writes (contents, issues, status or commits) must set `cancel-in-progress: false`. Run the workflow checker before push; P13 fails a writing workflow with cancel-in-progress true. No new rule was needed for this cause; this entry records the four window runs caught by the existing P13 guard.

## 2026-12-17 - new workflow missing from VacuaInterval policy registry and reviewed writers (K-32) - VacuaInterval

Seen: 2026-12-14

Status: closed.

Symptom: `BOOK-VACUA ecosystem lint` failed with `UNREGISTERED hosted-gate-tests.yml` / `NO_CONCURRENCY hosted-gate-tests.yml` or `UNREGISTERED self-check.yml`; `pre-push audit` failed with `AssertionError: Lists differ: ['self-check.yml: contents: write outside the reviewed writer', 'self-check.yml: git push outside the reviewed writer', ...] != []` and `PUSH BLOCKED - 1 failure(s)`.

Cause (K-32): VacuaInterval keeps two policy lists for its workflows: `ecosystem/registry.json` and the reviewed `WRITERS` set in `ops/hosted-gate/checks/faults.py`. New workflows landed on main without entries. `hosted-gate-tests.yml` (commit 974e34e) was unregistered and had no concurrency; `self-check.yml` (commit a6cb8ff) was missing from the registry and from `WRITERS`. The two gates failed 13 runs between 08:03Z and 22:06Z until both lists were updated.

Evidence: run 49240535880 (ecosystem lint, commit 974e34e, 2026-12-14T08:03:18Z) log `UNREGISTERED:1;NO_CONCURRENCY:1;WORKFLOWS:39`, `UNREGISTERED hosted-gate-tests.yml`, `NO_CONCURRENCY hosted-gate-tests.yml`. Later lint runs 49401124109, 49401511938, 49402286709, 49403348232 and 49403954692 (commits a6cb8ff to 5a4d058) log `UNREGISTERED:1;WORKFLOWS:40` and `UNREGISTERED self-check.yml`. The seven pre-push audit runs 49401124545, 49401511996, 49402286691, 49403348247, 49403435685, 49403954399 and 49404759536 (commit a6cb8ff to 3392819) log `AssertionError: Lists differ: ['self-check.yml: contents: write outside the reviewed writer', 'self-check.yml: git push outside the reviewed writer', 'self-check.yml: git push outside the reviewed writer'] != []` and `PUSH BLOCKED - 1 failure(s)`. The lint run 49407321295 (commit 25542a4, 22:19:52Z) passed after the fix.

Fixed by: commit 299e4d589addcd83423cd66f1bfc0984290367f4 (2026-12-14T10:15:38Z) registered `hosted-gate-tests.yml`; commit 25542a4489ea2464705d9db49ae919ca3c17914c (2026-12-14T22:19:49Z) registered `self-check.yml` in `ecosystem/registry.json` and as a reviewed writer in `ops/hosted-gate/checks/faults.py`. No rule was weakened. VacuaInterval PR #86 (merged at 84c0b45d) aligned every registry card and the `WRITERS` comment with all 37 workflow files. Added `scripts/check_vacuainterval_registry.py` (P47) with tests; wired into `scripts/check_all.py` and the nightly `.github/workflows/check-workflows.yml`; reports 0 findings on VacuaInterval and this repository. VacuaInterval PR #87 (merged at 97b62919) fixed the `book-vacua-approved-repair.yml` registry note to name `GITHUB_TOKEN` (`github.token`); no workflow file changed. Added `scripts/check_privileged_writers.py` (P48) with self-break tests for each rule; wired into `scripts/check_all.py` and the nightly `.github/workflows/check-workflows.yml`; reports 0 findings on this repository, VacuaInterval and all contract checkouts.

Did not work: rerunning the gates did not work while the cards were missing on main; keeping the entry only in an unmerged or closed pull request did not satisfy the gates.

Guard: P47 and P48

Prevention (K-32): run `python3 scripts/check_vacuainterval_registry.py <repo-root> --repo-name KingVacua/VacuaInterval` and `python3 scripts/check_privileged_writers.py <repo-root> --repo-name KingVacua/VacuaInterval` after a VacuaInterval workflow change. P47 automates registry/workflow name coverage, card shape and tier, direct local reusable call checks (`may_call` and `called_by`), a non-empty `writes` list for any workflow with a write scope or `git push`, and exact equality between reviewed `WRITERS` and workflows with `contents: write` or `git push`. P48 locks privileged writers (`environment-secret`, `branch`, and `main` through the GitHub API) to a dispatch-only privileged job, an `owner-only` tier, and a plain review note naming what it writes and which token or secret it uses; it includes a narrower declared permissions block as evidence in the finding. A person still reviews what each workflow truly reads and writes, including secret-backed or API writes that the permissions block does not show (such as `environment-secret`), the exact read/write tags and the tier. Report a workflow that writes more than it seems to need in the PR; never loosen a permission, delete a workflow or widen a write to make a list match. Add `concurrency:` with `cancel-in-progress: false`; run `python3 ecosystem/lint_workflows.py` and `python3 ops/hosted-gate/checks/faults.py` before merge. Never weaken or silence the registry or the reviewed-writer list.

## 2026-12-17 - optional Notion token absent failed state drift instead of skipping (K-33) - VacuaInterval

Seen: 2026-12-14

Status: closed.

Symptom: `BOOK-VACUA state drift` failed with exit 2 and `NOTION_TOKEN is not set. This check reads the Notion page, so it cannot run.`; another run added the annotation `NOTION_TOKEN is not set. Add the repository secret NOTION_TOKEN.`

Cause (K-33): the Notion compare is optional, but the workflow treated a missing `NOTION_TOKEN` as a hard failure even though the file-side state check needs no token. Runs 49238915229 (commit 0c84239, 07:52:13Z), 49245886214 (commit 4083057, 08:37:25Z) and 49351392477 (commit 815b651, 17:44:10Z) failed this way.

Evidence: run 49238915229, job `drift`, log `NOTION_TOKEN is not set. This check reads the Notion page, so it cannot run.` and `Process completed with exit code 2.`; run 49245886214 annotation `Process completed with exit code 2.`; run 49351392477 annotation `NOTION_TOKEN is not set. Add the repository secret NOTION_TOKEN.` and exit 1. Commit 755dde1f8775757982412b025dd3709d509aae1f added a notice step `NOTION publishing is off: NOTION_TOKEN is not set` and gated the compare step on its output while the file check still runs.

Fixed by: commit 755dde1f8775757982412b025dd3709d509aae1f `Skip the Notion compare cleanly when the key is absent`; the compare step is skipped visibly, the file-side check still runs, and no secret was added or guessed.

Did not work: exiting 1 or 2 with a request to create the secret did not work because the token is optional and the file check is public.

Guard: manual - waits on a NOTION_TOKEN Jermont holds to test the optional Notion compare path.

Prevention (K-33): split the workflow into a tokenless file check that always runs and a compare step gated by `if: steps.<id>.outputs.on == 'true'`. When the token is absent, print one notice saying the compare is skipped, exit 0 and keep the file check result. Never exit nonzero or report the compare as passed when the token is absent; test with the token unset.

## 2026-12-17 - self-check dispatch used workflow display name in URL (K-34) - Orca, VacuaInterval

Seen: 2026-12-14

Status: closed.

Symptom: self-check jobs failed with `http.client.InvalidURL: URL can't contain control characters. '/repos/.../actions/workflows/Apollyon heartbeat/dispatches' (found at least ' ')` or the same error naming `Apollyon read-only observer`.

Cause (K-34): the dispatch URL was built from the workflow display name instead of its workflow file name. Display names with spaces cannot go into a URL path. Runs 49399594431 (Orca), 49403442107 and 49404754200 (VacuaInterval) failed; Orca commit 71799a6 and VacuaInterval commit 3392819 changed dispatch to use the file name.

Evidence: run 49399594431, Orca job `Self-check and heal`, log `http.client.InvalidURL: URL can't contain control characters. '/repos/KingVacua/Orca/actions/workflows/Apollyon heartbeat/dispatches' (found at least ' ')`; run 49403442107, VacuaInterval job `Self-check and heal`, log `... '/repos/KingVacua/VacuaInterval/actions/workflows/Apollyon read-only observer/dispatches' (found at least ' ')`; run 49404754200 has the same VacuaInterval line. `tests/test_self_check.py` has `test_a_display_name_with_a_space_never_reaches_the_url`.

Fixed by: Orca commit 71799a65010992824af4e83ee4f3ff4ff6be48fc and VacuaInterval commit 339281966e8fb03a92dbb94fe75e21733124d774 dispatch by workflow file name; the canonical self-check test covers display names with spaces. Added `scripts/check_self_check_guard.py` (P46) with tests, wired into `scripts/check_all.py` and the nightly `.github/workflows/check-workflows.yml`; it reports 0 findings on this repository and all 18 contract clones.

Did not work: URL-encoding the display name or renaming the workflow was not a general fix; the API takes the workflow file name.

Guard: P46

Prevention (K-34): dispatch with the workflow file name or path, never the display name; encode path segments; keep `test_a_display_name_with_a_space_never_reaches_the_url`. When canonical `scripts/self_check.py` changes, copy it and re-render every workflow with P22. Run `python3 scripts/check_self_check_guard.py <repo-root> --repo-name KingVacua/<repo>` after a self-check script or test change; P46 fails a dispatch target that is not taken from `file` and a missing display-name test.

## 2026-12-17 - git push through GIT_CONFIG_* env failed authentication (K-35) - Orca, pre-push-audit

Seen: 2026-12-14

Status: closed.

Symptom: commit steps failed with exit 128 and `fatal: could not read Username for 'https://github.com': No such device or address`.

Cause (K-35): the workflows passed the git authorization header through `GIT_CONFIG_COUNT=1`, `GIT_CONFIG_KEY_0` and `GIT_CONFIG_VALUE_0` environment variables. The push did not use that header and git asked for a username. Runs 49400416510 (Orca self-check, commit 7815480) and 49402703726 (pre-push-audit uptime, commit 1979f44) failed this way.

Evidence: both logs show `fatal: could not read Username for 'https://github.com': No such device or address` and exit 128. Orca commit a6fa4ec75a14a15ac9a06b7b26901d8448f7c46c and pre-push-audit commits a3ce3d6 and fc483da replace `GIT_CONFIG_*` exports with `git config --local http.https://github.com/.extraheader "AUTHORIZATION: basic ..."`, then unset the header after push. `tests/test_self_check.py` checks the rendered workflow contains the local config header.

Fixed by: Orca a6fa4ec75a14a15ac9a06b7b26901d8448f7c46c and pre-push-audit fc483da (canonical self-check a3ce3d6) write the header with `git config --local` from an env token and clear it after push. Added `scripts/check_workflow_git.py` (P45) with tests, wired into `scripts/check_all.py` and the nightly `.github/workflows/check-workflows.yml`; it reports 0 findings on this repository and all 18 contract clones.

Did not work: passing the token through `GIT_CONFIG_*` environment did not authenticate the push; putting the token in the URL or command line would expose it and is not allowed.

Guard: P45

Prevention (K-35): write `http.https://github.com/.extraheader` with `git config --local` using a token from env, never on argv, and unset it on exit. Do not rely on `GIT_CONFIG_*` env for git push. Keep the rendered self-check test that checks the local config header; dry-run a push step before enabling it. Run `python3 scripts/check_workflow_git.py <repo-root> --repo-name KingVacua/<repo>` after a push step change; P45 fails a push with `persist-credentials: false` that misses the local header, misses the unset, or uses `GIT_CONFIG_*` env.

## 2026-12-17 - self-check keepalive committed without staging its file (K-36) - Orca

Seen: 2026-12-14

Status: closed.

Symptom: the `Monthly keepalive` job failed at `Add one line to the keepalive file` with `no changes added to commit (use "git add" and/or "git commit -a")`.

Cause (K-36): the workflow edited `.github/keepalive.md` and ran `git commit` without `git add`, so the commit found nothing staged. Run 49399594431 (Orca, commit f4d90c8) failed this way.

Evidence: run 49399594431, job `Monthly keepalive`, step `Add one line to the keepalive file`, log line `no changes added to commit (use "git add" and/or "git commit -a")` and exit 1. Orca commit 71799a65010992824af4e83ee4f3ff4ff6be48fc adds `git add -- .github/keepalive.md` before commit; `tests/test_self_check.py::test_the_rendered_keepalive_step_stages_the_file_before_committing` asserts it in the rendered workflow.

Fixed by: Orca commit 71799a65010992824af4e83ee4f3ff4ff6be48fc; the canonical self-check template now stages `.github/keepalive.md` and the rendered-workflow test covers it. Added `scripts/check_workflow_git.py` (P45) with tests, wired into `scripts/check_all.py` and the nightly `.github/workflows/check-workflows.yml`; it reports 0 findings on this repository and all 18 contract clones.

Did not work: rerunning or changing the commit message did not work because the file was never staged.

Guard: P45

Prevention (K-36): always `git add -- <changed path>` or `git add -A -- status` before commit; keep the rendered keepalive staging test; when the canonical template changes, copy it and re-render via P22, then run `python3 -m unittest tests/test_self_check.py`. Run `python3 scripts/check_workflow_git.py <repo-root> --repo-name KingVacua/<repo>` after a commit step change; P45 fails a `git commit` with no `git add` earlier in the same step.

## 2026-12-17 - self-check commit failed with empty git identity after rebase (K-37) - Orca

Seen: 2026-12-14

Status: closed.

Symptom: the `Self-check and heal` job failed in `Commit the status file when it changed` with exit 128 and `fatal: empty ident name (for <runner@...>) not allowed`.

Cause (K-37): after `git pull --rebase` was added, the rebase/commit step needed an author and committer identity. The workflow set identity only with `-c` on the commit command, so the rebase step ran without a name or email on the runner. Run 49401683768 (Orca, commit 907f0b0) failed this way.

Evidence: run 49401683768, job `Self-check and heal`, step `Commit the status file when it changed`, commit 907f0b0, log line `fatal: empty ident name (for <runner@...>) not allowed` and exit 128. Orca commit cdc0fff06fdfc73a8afa26bf389e38c9c02945b1 sets `GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL`, `GIT_COMMITTER_NAME` and `GIT_COMMITTER_EMAIL` in workflow env; canonical commit 53098fca7cb7d0106848baeda879512f650781ea does the same, and `tests/test_self_check.py` asserts all four keys in the rendered workflow.

Fixed by: Orca cdc0fff06fdfc73a8afa26bf389e38c9c02945b1 and canonical 53098fca7cb7d0106848baeda879512f650781ea set the four git identity environment variables before commit/rebase; the rendered test covers them. Added `scripts/check_workflow_git.py` (P45) with tests, wired into `scripts/check_all.py` and the nightly `.github/workflows/check-workflows.yml`; it reports 0 findings on this repository and all 18 contract clones.

Did not work: passing `-c user.name` only on `git commit` did not cover the rebase step, and the runner had no global git identity.

Guard: P45

Prevention (K-37): set `GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL`, `GIT_COMMITTER_NAME` and `GIT_COMMITTER_EMAIL` in workflow or job env before any commit or rebase. Do not rely on runner global git config; keep the rendered test asserting all four keys. Run `python3 scripts/check_workflow_git.py <repo-root> --repo-name KingVacua/<repo>` after an identity change; P45 fails a commit, rebase or pull with `--rebase` that lacks any of the four identity env keys or local `git config user.name` and `user.email` earlier in the step.

## 2026-12-17 - first live self-check ran before script and status folder existed (K-38) - VacuaInterval

Seen: 2026-12-14

Status: closed.

Symptom: a self-check run failed with `python3: can't open file '/home/runner/work/VacuaInterval/VacuaInterval/.github/self-check/self_check.py': [Errno 2] No such file or directory` and `fatal: pathspec 'status' did not match any files`.

Cause (K-38): `.github/workflows/self-check.yml` landed in commit a6cb8ff at 21:47:48Z before `.github/self-check/self_check.py` existed (commit d5cac6e at 21:59:50Z) and before any `status/` folder existed. Run 49402678809 at 21:55:55Z on commit 53098fc hit both faults.

Evidence: run 49402678809, job `Monthly keepalive`, log `python3: can't open file '.../.github/self-check/self_check.py': [Errno 2] No such file or directory` and exit 2; job `Self-check and heal`, log `fatal: pathspec 'status' did not match any files` and exit 128. Commits: a6cb8ff added workflow, d5cac6e6c9d569769c0376764a0a1e9dcb9b346d added the script, 5a4d058d036a48cba8d0563bcf0b242d4a07ccba added `mkdir -p` for the status and state folders.

Fixed by: commit d5cac6e6c9d569769c0376764a0a1e9dcb9b346d added `.github/self-check/self_check.py`; commit 5a4d058d036a48cba8d0563bcf0b242d4a07ccba made the workflow create the status and state folders before the first run. The canonical template stages the whole status folder and the rendered tests cover it. Added `scripts/check_self_check_guard.py` (P46) with tests, wired into `scripts/check_all.py` and the nightly `.github/workflows/check-workflows.yml`; it reports 0 findings on this repository and all 18 contract clones.

Did not work: adding the workflow before the script or status folder broke the first live run; adding only the script still left no status folder.

Guard: P46

Prevention (K-38): add `.github/workflows/self-check.yml`, `.github/self-check/self_check.py` and the `mkdir -p "$(dirname "$SELF_CHECK_STATUS")" "$(dirname "$SELF_CHECK_STATE")"` line (or equivalent) in one change. Copy the canonical script with P22, run `python3 -m unittest tests/test_self_check.py`, and check the first run on main after enabling the workflow. Run `python3 scripts/check_self_check_guard.py <repo-root> --repo-name KingVacua/<repo>` after a self-check workflow change; P46 fails a missing local self-check script and a staged `status` folder with no creation step.


## 2026-12-17 - Dependabot PR role check failed because the bot actor was not listed (K-39) - VacuaInterval-GraphicNovel, VacuaInterval-Canon

Seen: 2026-12-15

Status: closed.

Symptom: every Dependabot pull request failed the role check or the pre-push hook with `roles.json: member 'dependabot[bot]' is not listed (missing role)` / `actor 'dependabot[bot]' is an unlisted person`, and the hook tests ended with `AssertionError: 'FAIL: none' not found ... FAIL: roles` or `FAILED (failures=4)`.

Cause (K-39): Dependabot opens action-update pull requests under the actor `dependabot[bot]` and edits `.github/workflows/` action pins. Both repositories run `scripts/roles_check.py` against `roles.json`, but neither `roles.json` listed `dependabot[bot]`, so every Dependabot run failed before any update could pass. This is not a billing or quota failure and does not come from a test or workflow being wrong on main.

Evidence: VacuaInterval-GraphicNovel run 49753602331 (`ci.yml`, pull_request) on PR #5 shows `area '.github/workflows/' needs '*'; roles.json: member 'dependabot[bot]' is not listed (missing role); actor 'dependabot[bot]' is an unlisted person; allowed roles: editor, founder; allowed members: KingVacua (founder)`; run 49753602361 (`pre-push-audit.yml`, pull_request) shows the hook test failure `AssertionError: 'FAIL: none' not found ... FAIL: roles` and `FAILED (failures=4)`. Push runs 49753593502 and 49753593511 repeat the same failures on the Dependabot merge branch. VacuaInterval-Canon run 49767713169 and 49779654176 (`ci.yml`, pull_request) on PR #9 show `1 problem(s): - roles.json: member 'dependabot[bot]' is not listed (missing role)`. Locally, `GITHUB_ACTOR='dependabot[bot]' python3 -m unittest tests.test_write_status -q` fails three `FAIL: roles` tests in GraphicNovel, while the same command without that actor passes.

Fixed by: VacuaInterval-GraphicNovel `roles.json` adds `"dependabot[bot]": {"role": "editor"}` and VacuaInterval-Canon `roles.json` adds `"dependabot[bot]": {"role": "founder"}` (the only role in Canon that grants `*` for workflow files). Both open Dependabot PRs were brought up to date with main: GraphicNovel PR #5 merged main (`7e0bd84`) into `dependabot/github_actions/github-actions-1a08786932` in `3acd32ef65c202522df53220cdb3c17b92789d0c` and merged with a `merge` commit as `63d9e420838c62e9f4b3fd86807d12d6d638aa9b`; Canon PR #9 merged main (`643f201`) into `dependabot/github_actions/github-actions-d87422eef0` in `378748c911b4e6d48803dfd388dc6ee6ae6422f1` and merged with a `merge` commit as `8115ad62a1e2dc5efc9d23d8f8c7ad346a488c6b`. All PR checks and the newest main runs passed after the update; neither bump needed a guard change or extra workflow edit. GraphicNovel PR #9 is not a Dependabot PR; it was already merged earlier as the roles checker PR. GraphicNovel `scripts/check_all.py` now falls back to the founder member when `roles.json` has more than one member, so local runs and tests without an explicit actor still use an allowed person. Added `scripts/check_roles_bot.py` (P49) with break tests, wired into `scripts/check_all.py` and the nightly `.github/workflows/check-workflows.yml`; it reports 0 findings on this repository and skips repositories without `scripts/roles_check.py` plus a Dependabot config.

Did not work: ignoring Dependabot pull requests or removing workflow updates from `.github/dependabot.yml` would leave action pins stale or hide the failure; the role check itself is correct and only the missing bot entry needed to change.

Guard: P49

Prevention (K-39): when a repository runs `scripts/roles_check.py` and has `.github/dependabot.yml` (or `.github/dependabot.yaml`), add `dependabot[bot]` to `roles.json` with a role that grants `*` (editor or founder). Do not remove workflow updates from Dependabot to silence the failure. Run `python3 scripts/check_roles_bot.py <repo-root> --repo-name KingVacua/<repo>` or `--clones clones` after a roles or Dependabot change; P49 fails a repository with both files when `dependabot[bot]` is absent or its role lacks `*`.

## 2026-12-18 - P46 and P22 flagged an app self-check script with no self-heal workflow (K-40) - vacua-site, pre-push-audit

Seen: 2026-12-18

Symptom: the `workflow checker` failed in `Check every repository` on `main` after commit `76c8bec` with P46 findings for `KingVacua/vacua-site/scripts/self_check.py` and `KingVacua/vacua-site/tests/test_self_check.py`; after the P46 fix merged as commit `12a2fd3`, the next `main` run failed in the same step with P22 findings for the same site files.

Status: closed.

Cause (K-40): `scripts/check_self_check_guard.py` and `scripts/check_self_check_drift.py` treated any `scripts/self_check.py` as the self-heal template. `KingVacua/vacua-site` has no `.github/workflows/self-check.yml` and no `.github/self-check/self_check.py`; its `scripts/self_check.py` runs the site's own checks and `tests/test_self_check.py` tests that runner. P46 reported a missing workflow dispatch URL and a missing display-name regression test; P22 reported a missing heal script and a missing self-check workflow, none of which belong to the site app.

Evidence: `pre-push-audit` `workflow checker` run 50220057457, job 154885153990, commit 76c8bec240c85c037cf1372fdda27ad6bc9d4d44, step `Check every repository`, ended with exit code 1 and reported `KingVacua/vacua-site/scripts/self_check.py:1: P46 no workflow dispatch URL found in the script` and `KingVacua/vacua-site/tests/test_self_check.py:1: P46 test test_a_display_name_with_a_space_never_reaches_the_url is missing`. Run 50227746537, job 154910215123, commit 12a2fd391445f9dc36e0d5344d566d108d3addb7, failed in the same step with `KingVacua/vacua-site/.github/self-check/heal_missed_schedules.py:1: P22 .github/self-check/heal_missed_schedules.py is missing. Copy scripts/heal_missed_schedules.py from KingVacua/pre-push-audit into it.` and `KingVacua/vacua-site/.github/workflows/self-check.yml:1: P22 the repository has scripts/self_check.py but no .github/workflows/self-check.yml. Render the workflow from the template and commit it.` The site repo was not edited.

Fixed by: `scripts/check_self_check_guard.py` checks the canonical `scripts/self_check.py` only when the repository has `.github/workflows/self-check.yml` or `.github/self-check/self_check.py`; `scripts/check_self_check_drift.py` checks self-check templates only when the repository has the self-check workflow, the local template or the contract `self-check` need. A repository with only an app script named `scripts/self_check.py` is skipped by both. Template copies are still checked for the dispatch URL, display-name test, status-folder creation, heal copy and workflow render. Tests in `tests/test_self_check_guard.py` and `tests/test_check_self_check_drift.py` cover the app-script skip and the template-repo regressions.

Did not work: matching every file named `scripts/self_check.py` as the self-heal template made a valid site check look broken and did not catch a real self-check copy.

Guard: P46 and P22

Prevention (K-40): a check about the self-heal template applies only to repositories that have `.github/workflows/self-check.yml`, `.github/self-check/self_check.py` or the contract `self-check` need; do not match another repository's app script by its filename. Run `python3 scripts/check_self_check_guard.py <repo-root> --repo-name KingVacua/<repo>` and `python3 scripts/check_self_check_drift.py <repo-root> --canonical scripts/self_check.py --contract contract/contract.json --repo-name KingVacua/<repo>` or use `--clones clones` after a self-check script or test change. P46 fails a template copy with no workflow dispatch URL or missing display-name test, P22 fails a stale copy or a workflow that does not render, and both skip an app-only `scripts/self_check.py`.

## 2026-12-18 - pre-push audit blocked a branch push because the test suite failed (K-41) - pre-push-audit, VacuaInterval-Canon, VacuaInterval-GraphicNovel, VacuaInterval-RiftWardens, Orca, vacua-site

Seen: 2026-12-18

Symptom: the `pre-push audit` job went red with `PUSH BLOCKED — 1 failure(s), 0 warning(s)` and a test tail; issue #134 listed 161 push runs and 10 pull_request runs in pre-push-audit, 8 push runs in Canon, 8 in GraphicNovel, 8 in RiftWardens `audit.yml` and 3 in Orca as unclassified.

Status: closed.

Cause (K-41): the pre-push audit hook runs the repository test command (`unittest`, `pytest`, `make test`, `npm test`, `go test` or `cargo test`). A work-branch commit failed one or more tests, so the hook blocked the push and printed only the summary `PUSH BLOCKED`. The failing tests were branch mistakes: for example, pre-push-audit run 50219751338 added a temporary apply workflow that failed P25 and P37, Canon run 49794742473 failed 10 `refused: changelog check failed` tests, RiftWardens audit run 49389489078 failed `TestPictures` because `game/shots/offer.png` was not in the branch, and Orca run 49707433129 failed `tempfile.TemporavyDirectory`. The audit grouped all of them under the generic `PUSH BLOCKED` key line because the hook's 30-line tail often showed buffered stdout instead of the failing test name.

Evidence: run 50219751338 log has `✗ unittest failed — output tail:` and `PUSH BLOCKED — 1 failure(s), 0 warning(s)`; a local checkout at commit 6987b499 fails `test_pre_push_audit_workflows_pass` (P25 on `.github/workflows/__apply-red-runs-timeout.yml`) and `test_shipped_workflows_pass` (P37 workflow-level `contents: write`). Run 49794742473 log has `✗ unittest failed — output tail:`, `refused: changelog check failed` and `FAILED (failures=10)`. Run 49389489078 log shows the pytest failure `FileNotFoundError: .../game/shots/offer.png`. Run 49707433129 log shows `ERROR: test_heartbeat_handles_non_mapping_engine_entry` and `AttributeError: module 'tempfile' has no attribute 'TemporavyDirectory'`. Canon, GraphicNovel, RiftWardens and Orca hooks all print `failed — output tail:` and `✗ tests ... exited` lines.

Fixed by: `scripts/red_runs.py` now matches the hook test-failure lines and names K-41 before the generic PUSH BLOCKED summary; fixture `tests/fixtures/red_runs/causes` and test `test_new_causes_classify_with_fixture` cover it. The hook now runs `show_failures` instead of a plain 30-line tail: it prints each failing test name with a short reason for unittest, pytest, go test, cargo test and jest output, and falls back to the tail when no failure line is recognised. The block behaviour and exit code 1 are unchanged; `tests/test_pre_push_hook.py` checks the failing output and the passing exit code 0. All 17 hook copies are updated together because of P10, and no check was weakened. The canonical hook also has an optional Gate 6 for Godot headless checks: it runs the play-through and play-guide drift checks only when both game check scripts and a Godot binary (`GODOT_BIN`, `godot` or `godot4` on `PATH`) are present, and records a plain skip line without failing otherwise. The hook copies stay byte-identical through P10; `tests/test_pre_push_hook.py` covers the pass, failure, missing-script and missing-Godot paths.

Did not work: reading only the `PUSH BLOCKED` line hid which test failed and sent the audit to the wrong place; treating a blocked work-branch push as a live main break did not find a main bug.

Guard: manual - the branch owner runs the pre-push audit and fixes the failing branch tests before pushing.

Prevention (K-41): run the repository test command before you push, and fix the failing branch tests. Keep temporary apply workflows compliant with P1 to P50: add `# Purpose:` and `# State:`, use least-privilege permissions, add `timeout-minutes`, and pin actions with a release comment. Do not merge a red branch; the audit classifies a blocked branch push as K-41, not as a live main break.

## 2026-12-18 - BOOK-VACUA visual asset audit found a registry issue (K-42) - VacuaInterval

Seen: 2026-12-18

Symptom: `book-vacua-visual-assets.yml` failed with exit code 1 and printed `{"records": 4, "findings": 1}`; issue #134 listed 31 schedule, 15 push and 4 pull_request runs.

Status: closed.

Cause (K-42): `projects/BOOK-VACUA/visual-assets/monitor.py` exits 1 when `registry.json` has any finding. At commit 20efa2b the registry listed `BOV-CHAR-VHAEROK-REF-001` with a status other than `saved_verified`, so every run reported `pending_asset`; later main changed that asset to `saved_verified` and the current run reports `{"records": 4, "findings": 0}`.

Evidence: run 48958864476 job 150583154339 log prints `{"records": 4, "findings": 1}` then `Process completed with exit code 1.`. Running `python3 projects/BOOK-VACUA/visual-assets/monitor.py` at 20efa2b writes `visual-audit-report.json` with `{"type": "pending_asset", "asset": "BOV-CHAR-VHAEROK-REF-001"}`. Current main exits 0 with `findings: 0`.

Fixed by: the registry entry became `saved_verified`; `scripts/red_runs.py` now matches the monitor JSON and names K-42; fixture `tests/fixtures/red_runs/causes` covers it. No workflow was stopped or weakened.

Did not work: looking only at `Process completed with exit code 1.` hid the monitor JSON and the finding.

Guard: manual - the asset owner must finish the asset and set its registry status to `saved_verified`, or fix the registry finding.

Prevention (K-42): run `python3 projects/BOOK-VACUA/visual-assets/monitor.py` before you commit a visual asset or registry edit. Keep `path`, `sha256`, `linked_records` and `status` accurate; mark an asset `saved_verified` only after the file, hash and link are ready. Do not weaken the monitor to hide findings.

## 2026-12-18 - GDScript parse or compile error in a game script (K-43) - VacuaInterval-RiftWardens

Seen: 2026-12-18

Symptom: `godot.yml` and `fight-shots.yml` went red with `SCRIPT ERROR: Parse Error` or `SCRIPT ERROR: Compile Error`, `Failed to compile depended scripts` or `ERROR: Failed to load script ... with error "Parse error"`; issue #134 listed 16 godot push runs, 3 godot parse runs and 5 fight-shots runs.

Status: closed.

Cause (K-43): a pushed GDScript file had a parse or compile error, so the Godot headless import step stopped on the first script error. Examples: `world_rules.gd:1172 Identifier "beat" not declared`, `Function "apply_check()" not found`, `Cannot access non-static variable "traits" from the static function "resolve_check()"`, `Cannot find member "MID_AT" in base "res://fight/fight.gd"`, and `Failed to load script "res://fight/save_shots.gd" with error "Parse error"`.

Evidence: run 49451710017 job 152226513222 log shows the `world_rules.gd` parse errors and `Compile Error: Failed to compile depended scripts`; run 49448366739 has `Cannot find member "MID_AT"`; run 49451288647 log fails to load `res://fight/save_shots.gd` with `Parse error`.

Fixed by: `scripts/red_runs.py` now matches the GDScript error lines and names K-43; fixture `tests/fixtures/red_runs/causes` covers it. The branch owner fixes the script; no check was weakened.

Did not work: reading only the final `Process completed with exit code 1.` hid the script error lines.

Guard: manual - the branch owner runs `godot --headless --import` before pushing a script change.

Prevention (K-43): run the Godot headless import check before you push a GDScript change, and fix every parse or compile error on the branch. Do not merge a branch with red Godot script checks.

## 2026-12-18 - BOOK-VACUA reconciliation blocked on an open document finding (K-44) - VacuaInterval

Seen: 2026-12-18

Symptom: `book-vacua-reconciliation.yml` push failed with exit code 1 and printed `{"status": "blocked", "findings": 1}`; issue #134 listed 10 runs.

Status: closed.

Cause (K-44): `projects/BOOK-VACUA/reconciliation/document_checks.py` returns `status: blocked` when a structural check finds an error and exits 1 unless the status is `structurally_clear`. The log prints only the count; the finding detail is in `reconciliation-report.json`, for example a changed or missing record baseline on the branch.

Evidence: run 49343355973 job 151844408921 log prints `{"status": "blocked", "findings": 1}` then `Process completed with exit code 1.` on branch `chore/readme-facts` at `bff89fc`.

Fixed by: `scripts/red_runs.py` now matches the blocked JSON line and names K-44; fixture `tests/fixtures/red_runs/causes` covers it. The document owner fixes the finding; no check was weakened.

Did not work: looking only at `Process completed with exit code 1.` hid the blocked status and the finding count.

Guard: manual - the document owner must review the reconciliation finding and fix the document or record.

Prevention (K-44): run `python3 projects/BOOK-VACUA/reconciliation/document_checks.py --self-test` and a local check with the real event before you push a change under `canon/BRAIN.md` or `projects/BOOK-VACUA/**`; keep record metadata, indexes and parent entries consistent. Do not weaken the reconciliation gate to pass a finding.

## 2026-12-18 - coverage ratchet fell below the reviewed floor (K-45) - VacuaInterval

Seen: 2026-12-18

Symptom: `BOOK-VACUA Living World Tests` job `coverage-ratchet` failed with `coverage fell to 88 percent; the floor is 90 percent.`; issue #134 listed 3 push runs.

Status: closed.

Cause (K-45): the world test suite passed 164 tests, but measured coverage was 88 percent, below the 90 percent floor in `coverage-floor.json`; `world/coverage_gate.py` exits 1 when the total is below the floor.

Evidence: run 49031910530 job 150817644191 log shows `Ran 164 tests ... OK`, then `coverage fell to 88 percent; the floor is 90 percent.` and exit code 1.

Fixed by: `scripts/red_runs.py` now matches the coverage line and names K-45; fixture `tests/fixtures/red_runs/causes` covers it. The branch adds tests or changes the floor in a reviewed commit; no check was weakened.

Did not work: hiding the coverage gate or lowering the floor without a reviewed reason would hide the gap.

Guard: manual - the branch owner adds tests or changes `coverage-floor.json` only in a reviewed commit with a reason.

Prevention (K-45): run the coverage gate before you push a change under `projects/BOOK-VACUA/world`, add tests for new branches, and keep the floor honest. Change `coverage-floor.json` only in a reviewed commit that says why.

## 2026-12-18 - Playwright Chromium does not support the ubuntu26.04 runner image (K-46) - ApollyonCore

Seen: 2026-12-18

Symptom: `ci.yml` push and pull_request runs failed with `Error: ERROR: Playwright does not support chromium on ubuntu26.04-x64`; issue #134 listed 4 push and 4 pull_request runs.

Status: closed.

Cause (K-46): the GitHub hosted `ubuntu-latest` image moved to Ubuntu 26.04, and Playwright 1.56 rejects Chromium and its system dependencies on that distro. Playwright 1.61.0 is the first release that supports Ubuntu 26.04. This is a GitHub-side runner image change, not a repo test bug, billing or quota. The fix is to pin the Playwright job to `runs-on: ubuntu-24.04` or upgrade Playwright to 1.61.0 or later.

Evidence: run 45531627855 job 138928087912 log shows the runner image `ubuntu26/20261116.202` (Ubuntu 26.04.1), then `Cannot install dependencies for ubuntu26.04-x64 with Playwright 1.56.1!` and `Error: ERROR: Playwright does not support chromium on ubuntu26.04-x64` in the `Install Chromium and system dependencies` step. The three `test` jobs passed and the smoke test step was skipped. On current `main`, commit a57abba pinned `timeline-smoke` to `runs-on: ubuntu-24.04`; run 50235581911 job 154935670998 passed `timeline-smoke` on `ubuntu-24.04`, and all other jobs passed.

Fixed by: ApollyonCore commit a57abba (`ci: pin timeline-smoke to ubuntu-24.04 (Playwright unsupported on 26.04)`) set `timeline-smoke` to `runs-on: ubuntu-24.04`; the newest `main` CI run 50235581911 passed all jobs on 2026-12-18. Added `scripts/check_playwright_runner.py` (P50) and wired it into `scripts/check_all.py` and the nightly workflow checker; it checks every workflow in the contract repos and pre-push-audit itself and reports 0 findings across the 18 contract checkouts. Fixture tests in `tests/fixtures/playwright_runner` and `tests/test_playwright_runner.py` cover a real bad `ubuntu-latest` workflow, a pinned `ubuntu-24.04` job and a supported Playwright 1.61.0 job; `tests/test_guard_breaks.py` has a passing break row. `scripts/red_runs.py` matches the Playwright message and names K-46; fixture `tests/fixtures/red_runs/causes` and `tests/test_red_runs.py` cover it. No check was weakened and smoke test coverage stayed the same.

Did not work: rerunning on `ubuntu-latest` failed again because it still resolved to Ubuntu 26.04; the Playwright package does not support chromium on Ubuntu 26.04. Upgrading Playwright was not needed and would change more than the runner pin.

Guard: P50

Prevention (K-46): pin any job that runs Playwright to a supported runner image such as `ubuntu-24.04`, or pin Playwright 1.61.0 or later, which supports Ubuntu 26.04; do not use `ubuntu-latest` with an older Playwright version. Run `python3 scripts/check_playwright_runner.py <repo-root> --repo-name KingVacua/<repo>` or `--clones clones` after a workflow change; P50 fails a Playwright browser install on `ubuntu-latest` or another unpinned runner unless the workflow or repo pins a known supporting Playwright version. Do not remove the browser install step or weaken a check.

## 2026-12-18 - test suite failed on a pushed or pull-request commit (K-47) - vacua-site, Stocks-Financial, VacuaInterval, VacuaInterval-Canon, VacuaInterval-GraphicNovel

Seen: 2026-12-18

Symptom: pytest or unittest failed with `FAILED tests/...`, `FAIL: test_...` or `FAILED (failures=...)`; issue #134 listed these groups as unclassified, for example vacua-site `test_join_confirmation` 4 runs, Stocks-Financial `test_alerts` 3, VacuaInterval `book-vacua-canon-verify` 2, `book-vacua-world-tests` 2 and GraphicNovel `ci.yml` 2.

Status: closed.

Cause (K-47): a test assertion failed on the branch commit. The failure is the branch's own test or code, not a workflow, billing or quota problem. Many of these runs are on old or one-off branches that are not on main.

Evidence: run 49359365710 log has `FAILED tests/test_app.py::test_join_confirmation - assert 'You are on the list.' in ...`; run 49240891216 has `FAILED tests/test_alerts.py::test_post_success - AssertionError: assert False is True`; run 49240535912 has `FAILED (failures=4)`; run 49031875089 has `FAILED (errors=1)`; run 49727511746 has `FAILED (failures=1)`.

Fixed by: `scripts/red_runs.py` now matches pytest and unittest failure lines and names K-47 after the specific causes; fixture `tests/fixtures/red_runs/causes` covers it. No check was weakened.

Did not work: leaving every test assertion failure in the unclassified bucket hid that these were ordinary branch test failures.

Guard: manual - the branch owner fixes the failing test or code before merging the branch.

Prevention (K-47): run the test suite before you push; fix the failing test or code on the branch; do not merge a red branch. Check whether the branch is already closed or old before you debug main.

## 2026-12-18 - Solidity forge compile or test failed (K-48) - vacua-bridge

Seen: 2026-12-18

Symptom: `test.yml` push failed with `Error: Compiler run failed:` (4 runs) or `Tip: Run 'forge test --rerun' to retry only the 10 failed tests` (2 runs); issue #134 listed both groups as unclassified.

Status: closed.

Cause (K-48): the Foundry compile step failed, or `forge test` reported failed tests on the branch. The failure is a Solidity compiler or test problem in the branch.

Evidence: run 49242992216 log has `Error: Compiler run failed:`; run 49242757202 log has `Tip: Run 'forge test --rerun' to retry only the 10 failed tests`.

Fixed by: `scripts/red_runs.py` now matches the forge compiler and failed-test lines and names K-48; fixture `tests/fixtures/red_runs/causes` covers it. No check was weakened.

Did not work: looking only at the exit code hid the forge compiler or test failure.

Guard: manual - the branch owner runs `forge build` and `forge test` before pushing.

Prevention (K-48): run `forge build` and `forge test` before you push a Solidity change, and fix compile or test failures on the branch.

## 2026-12-18 - Godot reported resources still in use at exit (K-49) - VacuaInterval-RiftWardens

Seen: 2026-12-18

Symptom: `godot.yml` push failed with `ERROR: 1 resources still in use at exit (run with --verbose for details).`; issue #134 listed 4 runs.

Status: closed.

Cause (K-49): the headless Godot scene or test exited with a live object or resource reference; Godot reported the leak and returned exit code 1. The branch script did not free the node or resource before quit.

Evidence: run 49384659209 log has `ERROR: 1 resources still in use at exit (run with --verbose for details).` and exit code 1.

Fixed by: `scripts/red_runs.py` now matches the resource-leak line and names K-49; fixture `tests/fixtures/red_runs/causes` covers it. No check was weakened.

Did not work: looking only at the exit code hid the resource leak line.

Guard: manual - the branch owner frees nodes and resources before the headless test exits.

Prevention (K-49): free nodes, timers and resources before a headless Godot check exits; run the check with `--verbose` when a leak is reported and fix the script on the branch.

## 2026-12-18 - pre-push linter failed on shellcheck or ruff findings (K-50) - ApollyonCore, Helios, Orca, VacuaInterval-Canon, VacuaInterval-GraphicNovel, db-hygiene-audit, pre-push-audit, vacua-bridge, VacuaInterval-RiftWardens

Seen: 2026-12-18

Symptom: the pre-push audit on `fix/hook-exec-bit` failed with `✗ shellcheck failed:` or `✗ linters shellcheck FAILED;` in eight repositories; VacuaInterval-RiftWardens `audit.yml` push failed with `[FAIL] Linter: ruff check .` and `Push blocked: 1 failing check(s).`.

Status: closed.

Cause (K-50): the pre-push hook's linter gate failed on the branch. Possible causes checked: (1) shellcheck or ruff found a real warning/error in branch code; (2) the linter binary was missing or the wrong version; (3) the hook passed the wrong file list or hid the linter output. Evidence picks (1): the shellcheck logs name `SC2178`/`SC2128` in `hooks/pre-push-audit.sh` lines 361, 365 and 367, and the ruff log names `EXE001 Shebang is present but file is not executable` at `scripts/prepush_audit.py:1:1`; the linters ran and printed findings, and there is no command-not-found or missing-tool line.

Evidence: runs 49263579461, 49263578006, 49263579190, 49263579004, 49263578828, 49263578080, 49263577538 and 49263579011 (shellcheck), and runs 49241151214, 49241084847 and 49232029333 (ruff).

Fixed by: `scripts/red_runs.py` now matches the shellcheck and ruff pre-push lines and names K-50; fixture `tests/fixtures/red_runs/causes_closeout` covers both shapes. The old branches are not on main; no check was weakened.

Did not work: treating every `PUSH BLOCKED` line as K-41 hid these linter-only failures.

Guard: manual - the pre-push hook already runs shellcheck and ruff and blocks the push; the branch owner must fix the warning or executable bit.

Prevention (K-50): run the same shellcheck/ruff gate before pushing, fix `SC2178`/`SC2128` variable warnings and `EXE001` executable-bit errors, and never skip or silence the linter to make a push pass.

## 2026-12-18 - temporary apply workflow patch bundle failed to decode (K-51) - pre-push-audit, VacuaInterval-RiftWardens

Seen: 2026-12-18

Symptom: temporary `apply-*` workflows failed at the decode step with `gzip: stdin: invalid compressed data--format violated`, `gzip: stdin: unexpected end of file`, `gzip: stdin: invalid compressed data--crc error`, `gzip: stdin: invalid compressed data--length error`, `binascii.Error: Incorrect padding`, or `/tmp/<name>.b64: FAILED`.

Status: closed.

Cause (K-51): the temporary apply workflow decoded a base64-compressed patch bundle, and the bundle payload was corrupt or truncated. Possible causes checked: (1) truncated or corrupted base64/gzip/xz payload in the branch file; (2) the workflow used the wrong decoder or compression flag; (3) the source file was empty or missing a required tool. Evidence picks (1): the logs show gzip format/CRC/length errors and `binascii.Error: Incorrect padding` on the same bundle pipeline, and `base64 -d /tmp/arrears.b64` and `/tmp/followup.b64` report `FAILED` while the decoder commands (`gunzip`, `xz -dc`) are present.

Evidence: runs 49993327022, 49993141818, 49993005537, 49992667813 and 49992455511 (gzip format), 49997469670, 49997398336 and 49997325436 (unexpected end), 49721996491 and 50022759474 (`base64 -d` FAILED), 50014114827 (`Incorrect padding`), 50031800043 (CRC/length errors), and 50238186167 (`base64: error: invalid input`).

Fixed by: `scripts/red_runs.py` matches the gzip, padding and base64 FAILED lines and names K-51; fixture `tests/fixtures/red_runs/causes_closeout` covers it. The temporary workflows were removed with their branches; no check was weakened.

Did not work: rerunning the same corrupted bundle produced the same decode error.

Guard: manual - a temporary apply workflow must rebuild or re-encode the patch bundle, or be deleted, when its payload cannot be decoded.

Prevention (K-51): encode patch bundles from a clean generated file, check the gzip/xz round trip before committing, and never reuse a truncated base64 file; delete temporary apply workflows after use.

## 2026-12-18 - temporary apply workflow patch did not apply cleanly (K-52) - pre-push-audit

Seen: 2026-12-18

Symptom: temporary apply workflows failed with `error: the following file has local modifications:`, `error: patch failed:` / `patch does not apply`, or `missing expected text:`.

Status: closed.

Cause (K-52): the apply script tried to apply a patch or replace expected text that did not match the branch checkout. Possible causes checked: (1) the patch was generated against a different base and files changed since; (2) the temporary checkout had a modified or untracked patch file that blocked cleanup; (3) the apply script's expected text was stale. Evidence picks each per run: `.p41-patch-1.b64` had local modifications; `docs/OPERATIONS.md:6` patch failed and did not apply; `missing expected text: against rules P1-P39` came from the script's own check; the logs show no missing git or patch tool.

Evidence: runs 49996822769, 49997871776, 49993327168, 49993140258, 49993005727, 49992667832 and 50026510701, plus 50225809164 (`error: No valid patches in input (allow with "--allow-empty")` after downloading a patch from tmpfiles.org).

Fixed by: `scripts/red_runs.py` matches local-modification, patch-failure and missing-expected-text lines and names K-52; fixture `tests/fixtures/red_runs/causes_closeout` covers it. The temporary apply branches are gone; no check was weakened.

Did not work: forcing the apply step to reuse the same stale patch or text failed again.

Guard: manual - regenerate the patch from the current base or delete the temporary apply workflow; do not bypass the check it was applying.

Prevention (K-52): generate temporary patches from the current base, keep patch work files out of git, and run the apply script on a clean checkout; remove temporary apply workflows once their change is on its branch.

## 2026-12-18 - GitHub App token refused workflow file push without workflows permission (K-53) - pre-push-audit

Seen: 2026-12-18

Symptom: temporary apply workflows failed to push with `! [remote rejected] ... (refusing to allow a GitHub App to create or update workflow ... without `workflows` permission)`.

Status: closed.

Cause (K-53): a temporary apply workflow committed a change to a file under `.github/workflows/` and pushed it with a token that has no `workflows` permission. Possible causes checked: (1) the GitHub App or `GITHUB_TOKEN` lacks the `workflows` permission; (2) the branch changed a workflow file while the workflow used the default token; (3) a protected-branch rule rejected the push. Evidence picks (1): the rejection explicitly names the missing `workflows` permission and the workflow file (`.github/workflows/check-workflows.yml` or `.github/workflows/customer-intake.yml`); the push reached GitHub, so this was not a local or non-fast-forward error.

Evidence: runs 49997547932, 49996981619, 50027249707 and 50219751629.

Fixed by: `scripts/red_runs.py` matches the GitHub App workflow-permission rejection and names K-53; fixture `tests/fixtures/red_runs/causes_closeout` covers it. The temporary branch changes were not merged; no check was weakened.

Did not work: retrying with the same token did not grant the missing permission.

Guard: manual - grant the GitHub App `workflows` permission or push workflow-file changes with an owner token / reviewed PR; do not remove the workflow permission rule.

Prevention (K-53): when an automation must change `.github/workflows/`, give its GitHub App the `workflows` permission before the push, or leave the workflow change out of the temporary apply branch and make it in a reviewed pull request.

## 2026-12-18 - temporary apply workflow embedded patch script syntax or name error (K-54) - pre-push-audit, Orca

Seen: 2026-12-18

Symptom: temporary `apply-branch-patch` workflows failed with a Python traceback in `_branch_patch.py` / `_branch_patch_NN.py`: `NameError: name 'replace' is not defined`, `SyntaxError: Non-UTF-8 code starting with ...` or `SyntaxError: unterminated string literal`.

Status: closed.

Cause (K-54): the temporary apply workflow wrote an embedded patch script that was malformed or called a string method without its receiver. Possible causes checked: (1) heredoc/YAML quoting or binary encoding corrupted the embedded script; (2) the generated script called `replace` as a bare function instead of a string method; (3) the wrong interpreter or file path ran a binary as Python. Evidence picks (1) and (2): the traceback names the generated `_branch_patch_02.py` line 2 with `NameError: name 'replace' is not defined`; the Non-UTF-8 error points at `_branch_patch.py` line 47; Orca names `_branch_patch_09.py` line 4 with an unterminated quoted string.

Evidence: runs 49706428851, 49706371645, 49706212289, 49707250897 and 49707183830.

Fixed by: `scripts/red_runs.py` matches the embedded apply-script traceback and names K-54; fixture `tests/fixtures/red_runs/causes_closeout` covers it. The temporary apply branches are gone; no check was weakened.

Did not work: rerunning the same generated script failed at the same line.

Guard: manual - regenerate the temporary apply script with correct quoting/encoding or delete the temporary workflow.

Prevention (K-54): keep embedded scripts in a quoted heredoc with an explicit encoding, test the generated script before running it, and delete temporary apply-branch workflows after use.

## 2026-12-18 - CI job referenced a test or script path not in the branch (K-55) - vacua-site

Seen: 2026-12-18

Symptom: vacua-site `ci.yml` failed with `ERROR: file or directory not found: tests/test_host_ready.py`, `python: can't open file '.../scripts/launch_report.py': [Errno 2] No such file or directory` (and the same for `env_check.py` / `launch_check.py`), or `ERROR: file or directory not found: tests/test_look.py`.

Status: closed.

Cause (K-55): a CI job invoked a test or script path that was not present on the branch commit. Possible causes checked: (1) the branch changed the workflow or added a call before adding/renaming the file; (2) the workflow had a wrong path or typo; (3) checkout ran in the wrong directory or was empty. Evidence picks (1)/(2): the error names the exact missing path, while other steps ran from the repository root and checkout succeeded; no checkout error appears.

Evidence: runs 49727142992, 49727093387 and 49727024523 (`tests/test_host_ready.py`); 49747597736, 49745136475 and 49739731207 (`scripts/launch_report.py`, `env_check.py`, `launch_check.py`); 49742439127 (`tests/test_look.py`); 50328790693 (GraphicNovel `1 problem(s): - .github/workflows/ci.yml runs 'scripts/issue_status.py', but that file does not exist`); and 50304083661 (RiftWardens `ERROR: Attempt to open script 'res://tests/play_through_check.gd' resulted in error 'File not found'`, also with gdscript lint/format K-65).

Fixed by: `scripts/red_runs.py` matches pytest's missing-file line and Python's `can't open file ... [Errno 2]` line and names K-55; fixture `tests/fixtures/red_runs/causes_closeout` covers both. Added `scripts/check_workflow_paths.py` (P53) and wired it into `scripts/check_all.py` and the nightly workflow checker; fixtures in `tests/fixtures/workflow_paths` and `tests/test_workflow_paths.py` cover a missing script, missing prefixed paths, URLs, globs, variables, pattern values, quoted heredocs, generated temp files, working directories, `cd`, checkout folders and unparsable commands; `tests/test_guard_breaks.py` has a passing break row. The branch changes are gone; no check was weakened.

Did not work: rerunning the workflow did not add the missing file.

Guard: P53

Prevention (K-55): run the workflow command and check the named test or script path exists in the commit before pushing; keep the workflow change and file addition in the same commit. Run `python3 scripts/check_workflow_paths.py <repo-root> --repo-name KingVacua/<repo>` or `--clones clones` after changing a workflow command; P53 fails a run command that names a missing repository script or test path.

## 2026-12-18 - CI docs truth or wiring check failed on a branch (K-56) - VacuaInterval-GraphicNovel

Seen: 2026-12-18

Symptom: GraphicNovel `ci.yml` push failed with `3 problem(s): docs/CROSS-CHECK.md:3: names file 'tests/test_check_audit.py', which does not exist now` (three runs) or `1 problem(s): scripts/doc_truth_check.py: check file is not run by any workflow in .github/workflows/` / `scripts/write_status.py: check file is not run by .github/workflows/ci.yml` (two runs).

Status: closed.

Cause (K-56): the branch's documentation references and workflow wiring were out of date. Possible causes checked: (1) a branch deleted or renamed a test file while docs still named it; (2) a new check/status script was not added to a workflow; (3) the problem was only an old branch not on main. Evidence picks (1) and (2): the doc-truth log names the missing `tests/test_check_audit.py` and the wiring log names the unwired script and workflow file; the checks ran to completion and printed the problem lines.

Evidence: runs 49954422936, 49954260647 and 49954145895 (doc truth), and 49752286875 and 49748036948 (wiring).

Fixed by: `scripts/red_runs.py` matches `N problem(s):` followed by a docs/plans/scripts problem line and names K-56; fixture `tests/fixtures/red_runs/causes_closeout` covers it. The branch changes were not merged; no check was weakened.

Did not work: ignoring the old branch's red run did not fix the branch docs/wiring.

Guard: manual - update the doc references or wire the script into a workflow on the branch, then let the existing doc-truth and wiring checks pass.

Prevention (K-56): when renaming a test or adding a script, update every doc/knowledge reference and add the script to the workflow in the same change.

## 2026-12-18 - CI tests failed because required runtime settings were missing (K-57) - vacua-site

Seen: 2026-12-18

Symptom: vacua-site `ci.yml` failed in Unit tests with `SystemExit: missing required settings: DATABASE_URL, VACUA_EMAIL_SENDER, RESEND_API_KEY, VACUA_SECRET_KEY` and seven errors in `tests/test_smoke_live.py`.

Status: closed.

Cause (K-57): `app.main` raises `SystemExit` at import when required settings are absent, and the CI job did not provide them. Possible causes checked: (1) the branch added new required settings without updating the CI environment; (2) the workflow lacked env values or repository secrets; (3) the tests imported the app before providing a test environment. Evidence picks (1) and (3): the branch `feature/owner-customer-list` changed the app to check four settings at import, the log names all four missing values, and the Unit tests job imported the app without those env values. The same branch's Container start job also failed with `FAIL Test signup: GET / answered HTTP 200 but has no form open field`; that is a separate form regression noted in the report.

Evidence: runs 49788972330 (push) and 49789009840 (pull_request), commits on `feature/owner-customer-list`, log `7 errors in tests/test_smoke_live.py` and `SystemExit: missing required settings: DATABASE_URL, VACUA_EMAIL_SENDER, RESEND_API_KEY, VACUA_SECRET_KEY`.

Fixed by: `scripts/red_runs.py` matches `SystemExit: missing required settings:` before the generic K-47 test pattern and names K-57; fixture `tests/fixtures/red_runs/causes_closeout` covers it. The branch was not merged; no check was weakened.

Did not work: adding only one setting would still leave the import check failing on the other required names.

Guard: manual - the branch owner must update the CI/test environment with all required settings (dummy values in CI is a decision for Jermont) or stop the tests importing the app before env is ready.

Prevention (K-57): when adding a required runtime setting, update the CI workflow and test fixtures in the same change with non-secret test values, and keep live smoke tests from importing the server app before the test environment is set.

## 2026-12-18 - unittest discover failed because the tests directory was not importable (K-58) - VacuaInterval-Canon, pre-push-audit

Seen: 2026-12-18

Symptom: `python3 -m unittest discover -s tests` failed with `ImportError: Start directory is not importable: 'tests'`.

Status: closed.

Cause (K-58): unittest discovery could not import the `tests` start directory on the old main commit. Possible causes checked: (1) the old commit lacked `tests/__init__.py` or the `tests` directory; (2) a branch deleted or moved tests; (3) the command ran from the wrong working directory. Evidence picks (1): both runs are older main commits (2026-12-15) whose later commits include the tests package, and the loader failed before finding any test; no branch deletion or working-directory error appears. The older report labelled them OLD-CANON-CI and OLD-PPA-WC-TEST.

Evidence: runs 49240675226 (Canon `ci.yml`, commit `main`) and 49262575504 (pre-push-audit `check-workflows.yml`, commit `main`), log line `ImportError: Start directory is not importable: 'tests'`; the follow-up adds run 50318020770 (workflow checker P52 finding `P52 unittest discover cannot recurse into tests below projects/BOOK-VACUA/ci_reporting because projects/BOOK-VACUA/ci_reporting/system_hygiene/__init__.py is missing`).

Fixed by: `scripts/red_runs.py` matches the unittest discovery ImportError and names K-58; fixture `tests/fixtures/red_runs/causes_closeout` covers it. Added `scripts/check_unittest_discover.py` (P52) and wired it into `scripts/check_all.py` and the nightly workflow checker; fixtures in `tests/fixtures/unittest_discover` and `tests/test_unittest_discover.py` cover a missing `__init__.py` with a top-level directory, a nested test folder without `__init__.py`, a nested separate project with `pyproject.toml`, a passing `__init__.py` package, pytest-only and no-test directories, working directory and `cd`; `tests/test_guard_breaks.py` has a passing break row. Later main commits carry the tests package; no check was weakened.

Did not work: rerunning the old commit could not make its missing/import-unfriendly tests directory discoverable.

Guard: P52

Prevention (K-58): keep `__init__.py` in a unittest discover test directory, and in every nested test folder, or keep the directory importable by the discover command. Run `python3 scripts/check_unittest_discover.py <repo-root> --repo-name KingVacua/<repo>` or `--clones clones` after changing a workflow that runs unittest discover or moving test folders; P52 fails a discover test directory that is not importable.

## 2026-12-18 - contract P42 reported a README path that does not exist (K-59) - pre-push-audit

Seen: 2026-12-18

Symptom: the nightly workflow checker failed with one finding: `README.md:10: P42 path `docs/scope.md` does not exist.`

Status: closed.

Cause (K-59): `KingVacua/apollyon-core` `README.md` described the work in `KingVacua/ApollyonCore` and named `docs/scope.md` as a bare path. That scope document exists only in `KingVacua/ApollyonCore`; `KingVacua/apollyon-core` has no `docs/` folder. The line looked like a link to a file in the placeholder repository, where no such file exists. Possible causes checked: (1) a stale link after a rename or removal; (2) a doc never added; (3) a wrong repository or path. Evidence picks the cross-repository wording: the scope document exists in `KingVacua/ApollyonCore`, the placeholder repository has no docs folder, and the P42 finding named the missing path in the placeholder README.

Evidence: run 50004738187, workflow `workflow checker`, job `check`, step `Check every repository`, commit on `main`, log lines `README.md:10: P42 path `docs/scope.md` does not exist.`, `1 findings`, `P1-P20 exit code: 1`, and `- Repositories checked: 18`. Fixed clone check: `python3 scripts/check_all.py apollyon-core --repo-name KingVacua/apollyon-core --skip-p26` printed `0 findings`.

Fixed by: rewording `KingVacua/apollyon-core` `README.md` to say `Its scope document lists what is implemented, what is proposed and what is deferred.` (`KingVacua/apollyon-core` PR #11, commit `f90c91a`). No file was added and no other file moved. `scripts/red_runs.py` still matches the P42 path finding line and names K-59; fixture `tests/fixtures/red_runs/causes_closeout` covers it. No pre-push-audit check was weakened.

Did not work: rerunning the checker did not change the README wording or add the missing doc.

Guard: P42 - the workflow checker runs P42 across all contract repositories; `KingVacua/apollyon-core` now describes the scope document in `KingVacua/ApollyonCore` without a bare path that points at the placeholder repository.

Prevention (K-59): in a README that points to another repository, name the other repository with the file or describe it without a bare repository-relative path; before linking a repository file from README, add the file in the same change, and run `python3 scripts/check_all.py <repo> --repo-name KingVacua/<name> --skip-p26` or `python3 scripts/check_doc_commands.py . --repo-name KingVacua/<name>` after moving, renaming or rewording docs.

## 2026-12-18 - Dependabot updater failed with dependency_file_not_found (K-60) - apollyon-core

Seen: 2026-12-18

Symptom: the apollyon-core Dependabot update run failed with `Dependabot encountered '1' error(s) during execution` and `dependency_file_not_found` with message `/action.yml or /.github/workflows/<anything>.yml not found`.

Status: closed.

Cause (K-60): Dependabot's GitHub Actions updater looked for an `action.yml` or `.github/workflows/*.yml` in `apollyon-core` and found none. Possible causes checked: (1) the repository had no workflow or action file at that time; (2) `.github/dependabot.yml` pointed at the wrong directory/ecosystem; (3) a Dependabot updater bug. Evidence picks (1): K-9 records that `apollyon-core` had no workflow file at all on 2026-12-14 and got `.github/workflows/ci.yml` during the K-9 fix; the updater error names the exact missing files and no config-path error appears.

Evidence: run 49387853044, `dynamic/dependabot/dependabot-updates`, 2026-12-14T20:41:42Z, log lines `| dependency_file_not_found | {`, `"message": "/action.yml or /.github/workflows/<anything>.yml not found"`, and `Error: The updater encountered one or more errors.`.

Fixed by: `scripts/red_runs.py` matches the dependency_file_not_found message and names K-60; fixture `tests/fixtures/red_runs/causes_closeout` covers it. Added `scripts/check_dependabot_manifest.py` (P51) and wired it into `scripts/check_all.py` and the nightly workflow checker; fixture tests in `tests/fixtures/dependabot_manifest` and `tests/test_dependabot_manifest.py` cover a bad `github-actions` config with no manifest, a workflow or root action file, a pip-only config and no config; `tests/test_guard_breaks.py` has a passing break row. `apollyon-core` gained `.github/workflows/ci.yml` under the K-9 fix; no check was weakened.

Did not work: relying on Dependabot while the repository had no workflow or action file did not produce an update.

Guard: P51

Prevention (K-60): if a repository enables Dependabot for GitHub Actions, land `.github/workflows/*.yml` (or `action.yml`) before enabling that ecosystem, or remove the ecosystem from `.github/dependabot.yml`. Run `python3 scripts/check_dependabot_manifest.py <repo-root> --repo-name KingVacua/<repo>` or `--clones clones` after changing Dependabot config or workflows; P51 fails a `github-actions` config with no workflow or action manifest.

## 2026-12-18 - bridge smoke test readiness check failed (K-61) - VacuaInterval

Seen: 2026-12-18

Symptom: `book-vacua-bridge-tests.yml` pull request failed with `RuntimeError: Readiness not reported ready` from `projects/BOOK-VACUA/bridge/smoke.py` line 37.

Status: closed.

Cause (K-61): the bridge smoke script checked the readiness response and raised when `status_code != 200` or the JSON `status` was not `'ready'`. Possible causes checked: (1) the bridge server failed to start or crashed; (2) the readiness endpoint answered with a non-200 code or a status other than `ready`; (3) the smoke script hit the wrong address or checked too early. Evidence picks (2): the traceback is raised in the readiness check line after the HTTP request returned, with no earlier connection-refused, startup traceback or timeout line in the log; the response was received but did not report ready. The log does not include the HTTP status or body, so it does not separate bad status from wrong JSON value.

Evidence: run 46108924134, `book-vacua-bridge-tests.yml` pull_request branch `bridge/live-head-check`, commit 2026-11-28T04:44:23Z, log line `RuntimeError: Readiness not reported ready` and `smoke.py` line 37.

Fixed by: `scripts/red_runs.py` matches the readiness RuntimeError and names K-61; fixture `tests/fixtures/red_runs/causes_closeout` covers it. The branch was not merged; no check was weakened.

Did not work: rerunning the branch did not make the bridge report ready.

Guard: P112 - `scripts/check_bridge_ready_guard.py` reads `KingVacua/VacuaInterval`'s `book-vacua-bridge-tests.yml`, `projects/BOOK-VACUA/bridge/smoke.py` and `projects/BOOK-VACUA/bridge/server.py` by path only and guards K-61's prevention rule: the workflow must build `bridge_core.py` before `smoke.py`, the smoke script must start the bridge, wait with a bounded loop before `/readyz`, check HTTP 200 and JSON status `ready` before the MCP probe, and fail with a `RuntimeError` that reads the response status code and body, and the server must return HTTP 200 with `ready` only when readiness passes and 503 with `not_ready` otherwise; missing files on `KingVacua/VacuaInterval` and unreadable, malformed or structurally broken files fail loud, a repository with none of the bridge files is skipped, findings name the file, line and K-61, and P112 reported 0 findings on all 18 contract checkouts, including `KingVacua/vacua-site` and `KingVacua/VacuaInterval` read by path only.

Prevention (K-61): start the bridge and wait for its readiness endpoint to return HTTP 200 with status `ready` before running the smoke test; include the response code/body in the failure message.

## 2026-12-18 - scheduled adaptive run hit HTTP 502 Bad Gateway (K-62) - VacuaInterval

Seen: 2026-12-18

Symptom: `book-vacua-adaptive.yml` scheduled run failed with `urllib.error.HTTPError: HTTP Error 502: Bad Gateway`.

Status: closed.

Cause (K-62): an HTTP request made by the scheduled adaptive workflow received a 502 Bad Gateway response. Possible causes checked: (1) transient upstream/API gateway outage; (2) wrong URL or proxy configuration; (3) a dependency service returning bad gateway. Evidence picks (1): the run is a single older schedule run on `main` (2026-12-06), the exception is the standard urllib `HTTP Error 502: Bad Gateway`, the log has no URL/config error or deployment change, and no repo fix was made for it; later scheduled runs do not carry this signature.

Evidence: run 47717248255, `book-vacua-adaptive.yml` schedule on `main`, created 2026-12-06T23:36:43Z, log line `urllib.error.HTTPError: HTTP Error 502: Bad Gateway`.

Fixed by: `scripts/red_runs.py` matches the HTTP 502 Bad Gateway line and names K-62; fixture `tests/fixtures/red_runs/causes_closeout` covers it. No code change was needed; no check was weakened.

Did not work: no code change could prevent a one-off upstream 502; rerunning later was the only recovery.

Guard: P111 - `scripts/check_scheduled_retry_guard.py` reads `KingVacua/VacuaInterval`'s `book-vacua-adaptive.yml` and `projects/BOOK-VACUA/adaptive/automation.py` by path only and guards K-62's prevention rule: the workflow must keep a `schedule` trigger so a transient failure stays retryable, must not hide a test failure with `|| true`, `continue-on-error: true` or a retry loop around a test command, and the automation script must not retry every HTTP status or use a broad `except Exception`/bare `except` retry that hides a real 4xx or test failure; an HTTP retry must filter for 429/500/502/503/504 and re-raise other errors. Missing files on `KingVacua/VacuaInterval` and unreadable, malformed or structurally broken files fail loud, a repository with neither adaptive file is skipped, findings name the file, line and K-62, and P111 reported 0 findings on all 18 contract checkouts, including `KingVacua/vacua-site` and `KingVacua/VacuaInterval` read by path only.

Prevention (K-62): none in repository code beyond keeping the scheduled request retryable; do not add a broad retry that hides a real 4xx or test failure.

## 2026-12-18 - temporary apply workflow git bundle was missing or truncated (K-63) - pre-push-audit

Seen: 2026-12-18

Symptom: the temporary `apply-p50.yml` workflow failed while reconstructing or fetching its git bundle: `tail: cannot open 'p50-parts/part-*' for reading: No such file or directory`, `fatal: early EOF` / `error: index-pack died`, or `fatal: '/tmp/p50.bundle' does not appear to be a git repository`.

Status: closed.

Cause (K-63): the temporary apply workflow used git bundle part files under `p50-parts/` and fetched `/tmp/p50.bundle`, but the bundle was not present, empty or truncated. Possible causes checked: (1) the part files or glob were missing on the branch; (2) the base64-decoded bundle was truncated or corrupt; (3) a later workflow edit fetched the bundle without rebuilding it. Evidence picks each per run: run 50241425826 has no `p50-parts/part-*` files; 50241844000, 50241947468, 50242034304 and 50242117901 decode a bundle that git rejects with `fatal: early EOF` and `error: index-pack died`; 50242833607 runs `git fetch /tmp/p50.bundle` without creating the bundle and git says the path is not a git repository.

Evidence: runs 50241425826 (`tail: cannot open 'p50-parts/part-*' for reading: No such file or directory`), 50241844000, 50241947468, 50242034304 and 50242117901 (`fatal: early EOF`, `error: index-pack died`), and 50242833607 (`fatal: '/tmp/p50.bundle' does not appear to be a git repository`).

Fixed by: `scripts/red_runs.py` matches the missing part glob, early EOF/index-pack death and missing bundle lines and names K-63; fixture `tests/fixtures/red_runs/causes_followup` covers the shapes. The temporary apply branch is not on main; no check was weakened.

Did not work: retrying `git fetch` with the same missing or truncated bundle failed the same way.

Guard: P110 - `scripts/check_bundle_guard.py` reads every workflow in a checkout and checks each job that fetches, pulls or clones a `.bundle` file: the bundle must be built in the same job before the fetch (`git bundle create` or a base64 decode from part files), `git bundle verify` must run before the fetch, a part-file glob must have an empty-glob guard that fails when the glob matches no files, a decoded bundle must pass `[ -s <bundle> ]` before the fetch, and the branch must keep the matched part files with at least one match and no empty part; a job or workflow with no bundle fetch is skipped, unreadable, malformed or structurally broken workflows fail loud, findings name the file, line and K-63, and P56 still blocks temporary apply workflow names on the default branch. P110 reported 0 findings on all 18 contract checkouts, including `KingVacua/vacua-site` read by path only.

Prevention (K-63): build and verify the git bundle (`git bundle verify`) in the same job that fetches it, keep all part files in the branch and fail when the part glob is empty or the decoded bundle is empty; delete temporary apply workflows after use.

## 2026-12-18 - temporary apply workflow hid its error behind a redirected subshell (K-64) - pre-push-audit

Seen: 2026-12-18

Symptom: temporary `apply-p50.yml` runs failed with `Process completed with exit code 1.` and no error message in the job log.

Status: closed.

Cause (K-64): the workflow ran `set -uo pipefail` inside a step whose outer shell was `/usr/bin/bash -e`; the subshell `( ... ) > /tmp/apply.log 2>&1` returned nonzero, so bash exited at that line before `code=$?` and `cat /tmp/apply.log` could run. Possible causes checked: (1) output was redirected to `/tmp/apply.log` while outer `-e` ended the step before printing it; (2) the bundle decode or fetch failed inside the subshell; (3) the push was rejected and hidden. Evidence picks (1): the log shows the redirected subshell and `##[error]Process completed with exit code 1.` with no other error text; the next workflow commit `Disable outer errexit in P50 apply workflow` changed the shell handling.

Evidence: runs 50242370553 and 50242486865, step `Run set -uo pipefail`, log line `Process completed with exit code 1.` with no error message, and commit title `Disable outer errexit in P50 apply workflow` (run 50242667884) in the same temporary branch.

Fixed by: `scripts/red_runs.py` matches the redirected `/tmp/apply.log` pattern and names K-64; fixture `tests/fixtures/red_runs/causes_followup` covers it. The temporary apply branch is not on main; no check was weakened.

Did not work: adding logging while the outer shell still had `-e` left the log hidden and exited before printing it.

Guard: P109 - `scripts/check_redirected_log_guard.py` reads every workflow in a checkout and fails a step that redirects output to a log and captures `$?` or prints the log unless it puts `set +e` before the redirected command, captures its exit code with `code=$?`, prints the captured log before exiting, and checks or returns that exit code; a plain log writer with no capture or print is skipped, unreadable, malformed or structurally broken workflows fail loud, and findings name the file, line and K-64. P56 still blocks temporary apply/import workflow names on the default branch.

Prevention (K-64): use `set +e` around a redirected command, capture its exit code, print the captured log before exiting, and delete temporary apply workflows after use.

## 2026-12-18 - GDScript lint or format check failed (K-65) - VacuaInterval-RiftWardens

Seen: 2026-12-18

Symptom: RiftWardens `godot.yml` `gdscript` job failed with `Failure: 574 problems found` and `24 files would be reformatted, 51 files would be left unchanged.`; the same run's `headless` job also failed with a missing `res://tests/play_through_check.gd` (K-55).

Status: closed.

Cause (K-65): the branch's GDScript files failed the `gdlint` and `gdformat --check` steps in the `gdscript` job. Possible causes checked: (1) the branch added or edited GDScript with lint/format violations; (2) the wrong gdtoolkit version or rule set ran; (3) the job checked generated files outside the branch change. Evidence picks (1): the log lists 574 `gdlint` problems in the branch scripts, including `Max allowed line length (100) exceeded (max-line-length)`, `Max allowed file lines num (1000) exceeded (max-file-lines)`, `Definition out of order in global scope (class-definitions-order)` and `more than 6 return statements (max-returns)`, and `gdformat --check game` reports 24 files would be reformatted; the local tools and commands ran to completion.

Evidence: run 50304083661, `godot.yml` push on branch `play-through-piece-5`, commit `0365b90`; `2_gdscript.txt` log lines `Failure: 574 problems found`, `game/server/client.gd:1487: Error: Max allowed file lines num (1000) exceeded (max-file-lines)`, `24 files would be reformatted, 51 files would be left unchanged.`; the `headless` job also logged `ERROR: Attempt to open script 'res://tests/play_through_check.gd' resulted in error 'File not found'.` (K-55).

Fixed by: `scripts/red_runs.py` matches the gdlint failure count, lint rule lines and gdformat summary and names K-65 before the generic Godot resource-leak and missing-script patterns; fixture `tests/fixtures/red_runs/causes_followup` covers it. The branch was not merged; no check was weakened.

Did not work: running the headless check alone did not fix the style job; both jobs run in `godot.yml`.

Guard: P72 - `scripts/check_gdscript_gate.py` runs in `scripts/check_all.py` on any checkout that carries `.github/workflows/godot.yml`. The branch owner still runs `gdformat` and `gdlint` (or the repository's GDScript style gate) before pushing; the workflow's existing gdtoolkit steps stay unchanged.

Prevention (K-65): run the repository's `gdformat` and `gdlint` checks on changed GDScript before pushing, fix line length, file length, definition order and return-count findings, and add any new Godot test script named by the workflow in the same change (K-55). P72 (`python3 scripts/check_gdscript_gate.py <repo-root> --repo-name owner/name`) checks that the `godot.yml` `gdscript` job keeps `gdparse` blocking, keeps the pinned `gdtoolkit==X.Y.Z` install and the `gdlint game` and `gdformat --check game` steps, and that every `res://...gd` script named by the workflow exists and is not empty.

## 2026-12-18 - pre-push hook copies drifted from the canonical hook (K-66) - pre-push-audit, 16 repos, VacuaInterval-RiftWardens

Seen: 2026-12-18

Symptom: workflow checker runs on `main` failed with P10 findings: `KingVacua/<repo>/hooks/pre-push-audit.sh:...: P10 hooks/pre-push-audit.sh differs from the canonical copy`.

Status: closed.

Cause (K-66): after the canonical pre-push hook changed on main, repository hook copies did not match the canonical `hooks/pre-push-audit.sh`. Possible causes checked: (1) the canonical hook changed before its copies were synced; (2) a repository copy changed independently; (3) P10 compared the wrong files. Evidence picks (1)/(2): run 50234792109 reported 16 P10 differences (old copies 22871 bytes against canonical 26564 bytes); later runs reported RiftWardens copy 28733 bytes against canonical 26564 bytes; each finding names `hooks/pre-push-audit.sh` and the byte counts, and the current workflow checker on main is green.

Evidence: runs 50234792109 (P10, 16 findings), 50319422271 (P10, 1 finding: `KingVacua/VacuaInterval-RiftWardens/hooks/pre-push-audit.sh:7: P10 hooks/pre-push-audit.sh differs from the canonical copy (28733 bytes here, 26564 bytes there).`) and 50321379573 (same RiftWardens finding).

Fixed by: `scripts/red_runs.py` matches the P10 canonical-copy drift finding and names K-66; fixture `tests/fixtures/red_runs/causes_followup` covers it. The hook copies were synced on main (current workflow checker is green); no check was weakened.

Did not work: leaving copies out of sync after the canonical hook change kept the workflow checker red.

Guard: P10

Prevention (K-66): when the canonical `hooks/pre-push-audit.sh` changes, copy it to every repository in the same change (or roll it back together) and run `python3 scripts/check_hook_drift.py` / the workflow checker before pushing; never weaken P10 to hide a drifted copy. From the drifted repository, the exact one-line fix is `cp ../pre-push-audit/hooks/pre-push-audit.sh hooks/pre-push-audit.sh`; keep the same mode and open one PR. Drift can point either way: read the whole local change, promote it into canonical only when it is stricter or equal and canonical's full gate passes, and never promote a looser rule. The P10 separator rule promoted from apollyon-core requires `^=======[[:space:]]*$`, so a bare conflict separator with trailing spaces or CRLF blocks the push; `tests/test_hook_conflict_separator.py` guards it and `tests/test_copy_drift_schedule.py` names it. If a copy has a local change, report each change in `docs/SERVICE-RUNBOOK.md` with its protecting test and whether it is stricter, equal or looser; keep canonical strictest, sync the copy byte for byte after promotion, and stop and report if a synced repo's tests fail rather than weaken the copy. The P21 checker hardening promoted from StepOne keeps canonical's structure and adds the 1 MiB `MAX_WORKFLOW_BYTES` cap, 300-character `clean_text`, strict `validate_doc` with valid `on.schedule` lists and duplicate-key/type errors, `read_workflow_file` symlink refusal, out-of-repo and untracked script findings, plain git errors and duplicate step IDs; `tests/test_check_workflows.py::HardeningTest` and `tests/test_copy_drift_schedule.py` guard it. The P22 hardening promoted from automations is guarded by `tests/test_self_check_hardening.py` and `tests/test_copy_drift_schedule.py`; it adds redaction, the shared state lock, DST-safe local windows, strict schedule/script/cron validation, strict state schema, full-disk write errors as `InputError`, short skip reasons and nonzero state-failure exits. The P22 catch-all HTTP 500 skip path is rejected: canonical stays fail-fast under `tests/test_self_check.py::test_a_dispatch_500_is_not_recorded_as_skipped`, and the two automations tests that depended on the looser path are tightened in the sync; `test_keeper_hardening.py::HealHardeningTest` is tightened to the strict state, cron and exit-code rules.

## 2026-12-18 - site payload fixture was stale after a public intake change (K-67) - pre-push-audit

Seen: 2026-12-18

Symptom: `site-payload-drift.yml` failed on a push to `main` with `Site payload fixture stale for service-request: public KingVacua/vacua-site app/intake.py at main differs from tests/fixtures/site_payload/app_intake.py.`

Status: closed.

Cause (K-67): the pinned site payload fixture and manifest still named the previous `vacua-site` `app/intake.py` commit after the public file changed. Possible causes checked: (1) the public intake payload changed without refreshing the pinned fixture; (2) the check read the wrong branch or repo; (3) the pinned fixture or manifest was corrupted. Evidence picks (1): the check fetched public `KingVacua/vacua-site` `app/intake.py` at `main`, the fixture pin differed, and the payload key match line still passed; #156 merged the intake hardening and the fixture was refreshed in #158 (`ab86e92`).

Evidence: run 50331035241, workflow `site-payload-drift.yml`, push on `main`, commit `2ccbc6b` (#156); job log line `Site payload fixture stale for service-request: public KingVacua/vacua-site app/intake.py at main differs from tests/fixtures/site_payload/app_intake.py.`; the same log says `Site payload matches customer intake for service-request: name, email, repository, note, site_reference_id.`

Fixed by: `scripts/red_runs.py` matches the stale fixture line and names K-67; fixture `tests/fixtures/red_runs/causes_followup` covers it. `ab86e92` refreshed `tests/fixtures/site_payload/app_intake.py` and the manifest pin; no check was weakened.

Did not work: keeping the old pinned fixture made the live check fail on every push that reached it.

Guard: P71 - `scripts/check_site_payload_guard.py` runs in `scripts/check_all.py` on a checkout that carries `contract/contract.json`. The live `site-payload-drift` workflow still runs `scripts/check_site_payload.py --live` on each push to `main` and daily; the owner must refresh the pinned fixture with the `docs/SERVICE-RUNBOOK.md` steps.

Prevention (K-67): after a public change to `KingVacua/vacua-site` `app/intake.py`, refresh the pinned fixture and `config/site_payload.json` commit/blob pin in the same change, then run `python3 scripts/check_site_payload.py --live`; never weaken the live check to hide drift. P71 (`python3 scripts/check_site_payload_guard.py . --repo-name KingVacua/pre-push-audit`) checks that the manifest pins match the fixture header and body blob, the live check script and its stale-fixture break tests stay, and `site-payload-drift.yml` keeps its push and schedule triggers and runs `--live`.

## 2026-12-19 - keeper scripts trusted bad inputs and could look clean on empty data (K-68) - pre-push-audit

Seen: 2026-12-19

Symptom: the 24/7 keeper scripts could crash, write outside their checkout, duplicate a heal, or report a quiet or green result on bad or empty data.

Status: closed.

Cause (K-68): an adversarial review of the eight keeper scripts found unsafe file reads and state handling. Workflow, state, contract, status, repository-list and table files had no size cap, symlink boundary or UTF-8 check. Corrupt state could be read as empty, future and epoch-0 timestamps were accepted, duplicate runs and workflows were not consistently deduped, `find_live_breaks.py` printed `no live break` with no head run and matched issue markers by prefix, `uptime.py` accepted empty or mismatched status files as `ok`, and all eight scripts used stock `argparse`. Possible causes checked: (1) hostile or corrupt inputs; (2) writes escaping the checkout; (3) green output on empty data; (4) argument errors from stock `argparse`. Evidence picks all four: temporary fixtures reproduced each shape without network access.

Evidence: `tests/test_keeper_hardening.py` reproduces bad flags and missing values for all eight scripts, corrupt/empty/wrong-type/future/epoch-0 state and JSON, outside symlinks, oversized and non-UTF-8 workflows, duplicate crons, duplicate runs and cron entries, prefix marker collisions, a closed issue without a run id, a missing head run, and two `PYTHONHASHSEED` values for output stability. The full unittest suite and `check_all.py` stay green.

Fixed by: each script now reads files with a size cap, symlink boundary and UTF-8 check and prints one plain `Error:` line naming the file. State and JSON shapes and timestamps are validated, duplicate workflows and runs are skipped with one line, writes are atomic inside the checkout, heal never duplicates a dispatch, empty or mismatched uptime and live-break data is never green, findings and notices are sorted, and bad flags exit 1 with one plain line. Added the audit at `docs/audits/keeper-scripts-hardening.md` and `tests/test_keeper_hardening.py`. Canonical `self_check.py` and `heal_missed_schedules.py` copies are synced in this repository; no check was weakened and no other workflow was changed.

Did not work: tolerating corrupt state as empty could dispatch a healed workflow again; trusting empty API data or prefix markers could hide a missing run; stock `argparse` printed a usage dump instead of one plain error.

Guard: P46 and P22

Prevention (K-68): keeper scripts read every input with a bounded, root-contained, UTF-8 safe reader and refuse or skip bad data with one plain line naming the file. They never write outside their checkout, never repeat a heal, never report green on empty or missing data, sort their findings, and keep fake-transport tests for bad flags and hostile inputs. Run `python3 -m unittest tests.test_keeper_hardening -v`, the full unittest suite, `check_all.py` and `check_doc_commands.py` after changing a keeper script, and sync canonical self-check copies to every self-check repository so P22 stays green.

## 2026-12-19 - report and issue scripts trusted bad inputs and unsafe issue text (K-69) - pre-push-audit

Seen: 2026-12-19

Symptom: the report and issue scripts could print stock argparse usage, traceback on wrong-type or oversized inputs, write outside the requested path, reopen or duplicate an issue, or copy tokens, private paths and unsafe markdown into an issue body.

Status: closed

Cause (K-69): an adversarial review of `achievements.py`, `ecosystem_report.py`, `open_repeat_issues.py`, `site_payload_drift_issue.py` and `first_report.py` found unbounded and loosely typed input reads, stock argparse errors, unchecked dates and repository, run, job, issue and commit ids, arbitrary first open-issue selection, raw issue-body text and non-atomic or unguarded writes. Possible causes checked: (1) hostile or corrupt report inputs; (2) unsafe issue text and id path injection; (3) duplicate or premature issue reopening; (4) writes escaping the requested output path. Evidence picks all four: temporary fake-transport fixtures reproduced each shape without network access.

Evidence: `tests/test_report_scripts_hardening.py` reproduces bad flags and missing values for all five scripts, missing/empty/corrupt/wrong-type/oversized catalog, contract, causes, health, check output, manifest and README files, bad dates and ids, hostile workflow names and logs with tokens, paths, emails, HTML, mentions and markdown links, duplicate open issues, CRLF body repeats, closed issues, output/input path collisions and output symlinks. The full unittest suite and `check_all.py` stay green.

Fixed by: added shared `scripts/report_safety.py` with bounded strict UTF-8 reads, plain argument errors, id/date validation, safe text redaction, output collision checks and atomic writes; wired it into all five scripts and made small id/read fixes in `quota_failure.py`, `customer_status.py` and `add_customer_from_request.py`. Each script now gives one plain `Error:` line for bad data and exit 1 for bad flags; dates and ids are refused plainly; open issues are chosen deterministically and never duplicated; closed issues reopen only for a real new reason; issue bodies strip unsafe text and never leak tokens or private paths; outputs stay in their requested paths and inputs stay unchanged. Added the audit at `docs/audits/report-scripts-hardening.md` and `tests/test_report_scripts_hardening.py`. No check was weakened and no workflow was changed.

Did not work: tolerating wrong-type or oversized input as empty could hide a break; trusting raw issue data as markdown leaked tokens and private paths; stock argparse printed a usage dump instead of one plain error.

Guard: P70

Prevention (K-69): report and issue scripts read every input with a bounded strict UTF-8 reader, validate dates and ids before building paths or URLs, select one deterministic issue and never duplicate or lightly reopen one, redact tokens, emails, mentions, private paths, HTML and markdown links from issue text, keep writes atomic inside the requested paths, and keep fake-transport tests for hostile inputs. Run `python3 -m unittest tests.test_report_scripts_hardening -v`, the full unittest suite, `check_all.py` and `check_doc_commands.py` after changing a report or issue script; never weaken these checks to hide a bad input or an unsafe issue body. P70 keeps the shared report safety helper, the five guarded scripts and the fake-transport hardening tests wired in a checkout with `contract/contract.json`; run `python3 scripts/check_report_guard.py . --repo-name KingVacua/pre-push-audit` after changing any of them.

## 2026-12-19 - rehearsal scripts trusted bad inputs and could pass with a changed store or host clock (K-70) - pre-push-audit

Seen: 2026-12-19

Symptom: the customer lifecycle rehearsals used stock `argparse` usage dumps and exit 2, read the host clock when a date or month was missing, created a temp folder before checking input paths, had no step timeout or store validation, and could print tokens or private paths in error text.

Status: closed.

Cause (K-70): an adversarial review of `customer_rehearsal.py`, `lifecycle_rehearsal.py`, `month_rehearsal.py`, `intake_rehearsal.py`, `cancel_rehearsal.py` and `cancel_customer.py` found weak argument and path validation, missing store integrity checks after child steps, a host-clock dependency, unredacted error text and bytecode writes into the repository. Possible causes checked: (1) bad flags or input paths creating or using unsafe temp targets; (2) partial child failure, corrupt or read-only store files, missing output or a timed-out child passing or leaving debris; (3) real-clock date defaults changing results on month ends or leap days; (4) writes outside the temp folder and secret or private-path leaks. Evidence picks all four with fake clients and copied checkouts.

Evidence: `tests/test_rehearsal_hardening.py` reproduces bad flags, missing and empty values, bad input paths and symlinks, repo or non-empty temp targets, corrupt, missing, read-only and changed store files, child steps with non-zero exit and no output, child timeouts, host-clock reads, fixed dates across month end and leap day, repo and temp snapshots, redaction of tokens and home paths, and byte-identical output across `PYTHONHASHSEED` values and temp roots. The full unittest suite and `check_all.py` stay green.

Fixed by: added shared `scripts/rehearsal_safety.py` for plain argument errors, explicit date and month parsing, input file validation before temp creation, safe temp target validation and cleanup, explicit step timeout, customer store validation and redacted error text; wired it into all rehearsal scripts and `cancel_customer.py`, made `cancel_customer` usage errors exit 1, disabled bytecode writes before sibling imports, made rehearsal helper writes atomic, required `--month` or `--date`, added `--temp-dir` validation, updated `check_all.py` to pass a fixed offline date, and updated `docs/SERVICE-RUNBOOK.md`. Added `tests/test_rehearsal_hardening.py` and `docs/audits/rehearsal-hardening.md`. No money rule, price, customer wording or workflow was changed and no check was weakened.

Did not work: relying on stock `argparse` exit codes, a host-clock fallback for missing dates, or validating only after a step had already run allowed bad input or a silent partial change to look like a pass; printing raw exception text leaked tokens and private paths.

Guard: P69

Prevention (K-70): lifecycle rehearsal scripts parse explicit dates and months only, validate every input path and temp target before creating or writing anything, run each child step with an explicit timeout, validate the customer store after each successful child step, clean the temp folder on pass and fail, keep all writes inside the temp folder, disable bytecode writes before sibling imports, and redact tokens and private paths from every error line. Run `python3 -m unittest tests.test_rehearsal_hardening -v`, the full unittest suite and `check_all.py` after changing a rehearsal script; never weaken these checks to hide a bad input, a silent store change or a host-clock dependency. P69 keeps the shared rehearsal safety helper, the six guarded scripts and the hardening break tests wired in a checkout with `contract/contract.json`; run `python3 scripts/check_rehearsal_guard.py . --repo-name KingVacua/pre-push-audit` after changing any of them.

## 2026-12-19 - workflow shape repeated three old failures: workflow-only path filters, duplicate job commands and broad write permissions (K-71) - pre-push-audit

Seen: 2026-12-19

Symptom: three CI breaks came from workflow shape, not code: StepOne ran its checker and tests only on `.github/workflows/**` paths while code lived outside `.github/`; the book checks job ran the same build or check command twice and hit its 10-minute limit; and the book's `canon-drift.yml` granted a write permission at workflow level that only one job needs, leaving this repo's `workflow checker` red.

Status: closed.

Cause (K-71): existing rules covered part of the shape but not all of it. P12 already required every job to have `timeout-minutes`, and P37 already rejected every workflow-level write scope, so a separate timeout or permission rule would duplicate them. No rule checked a checker or test workflow whose path filter covered only `.github/` paths, and no rule checked a job that repeated the same script or step command. Possible causes checked: (1) workflow-only path filters skipping code changes; (2) two steps running the same script or command in one job; (3) missing job timeout; (4) workflow-level write permissions. Evidence picks one and two as the new gaps, while three and four are already caught by P12 and P37.

Evidence: `tests/test_workflow_shape.py` and `tests/fixtures/workflow_check/` cover bad and good workflows for P54 and P55. The new tests failed before the code change with `ModuleNotFoundError: No module named 'check_workflow_shape'`, then passed after the change. Fresh main clones of all 18 repos were checked; P54 and P55 reported 0 findings because StepOne and the book already fixed their main workflow files, and the existing P37 finding stayed `VacuaInterval-GraphicNovel/.github/workflows/canon-drift.yml:12`. Broader draft matches on clean repos were tightened: P54 now requires every positive path pattern to be under `.github/` and code outside `.github/`; P55 requires the same script with the same arguments, the same runner command, or the same full step command, and skips different arguments and mutually exclusive conditions.

Fixed by: added `scripts/check_workflow_shape.py` for P54 and P55, wired it into `scripts/check_all.py` and the nightly `workflow checker`, added it to `scripts/knowledge_check.py`, README rule and file tables, `docs/OPERATIONS.md` and the guard-break report, and kept P12 and P37 unchanged. No other repository or workflow was changed, and no hook gate or threshold was changed. The book's canon-drift permission fix stays with the book chat.

Did not work: duplicating P12 or P37 would create overlapping rules; flagging every workflow with a workflow-file path entry or every repeat of a script name flagged good blue-stage and multi-mode jobs; treating every broad path filter as a problem produced false findings on clean repos.

Guard: P54, P55

Prevention (K-71): checker and test workflows include the code paths they cover in every `push` and `pull_request` `paths:` filter, or remove the filter; one job runs each script, test command or step command once, and multi-mode calls pass different arguments or run in separate jobs. Keep each job's `timeout-minutes` (P12) and grant write scopes on the job that needs them, not at workflow level (P37). Run `python3 scripts/check_workflow_shape.py <repo-root> --repo-name KingVacua/<repo>` or `--clones clones` after changing workflow triggers or steps; P54 and P55 fail the shape with the file, line, job and K-71.

## 2026-12-19 - temporary apply or import workflow returned while applying a patch bundle (K-72) - pre-push-audit

Seen: 2026-12-19, when starting the workflow inventory and guard piece on `main` at `a3eff7a`.

Status: closed.

Symptom: the GitHub Actions workflow list showed 81 non-dynamic workflow names, mostly one-off `apply-*`, `__apply-*` and `import-*` helpers, while `.github/workflows/` on `main` held only 21 live files. A later patch could add a temporary apply/import workflow back to `main` with no check to stop it.

Cause (K-72): the repository already deleted the temporary apply and import workflows, but no rule checked workflow file names on the default branch. P25 checks purpose and state and P54/P55 check workflow shape, but only a rule that reads workflow file names can reject a new `apply-`, `__apply-`, `import-` or `__red_runs_import` file unless a live workflow is allowlisted with a reason.

Evidence: `git ls-tree -r --name-only HEAD .github/workflows` returned 21 files on 2026-12-19, none with a temporary apply/import prefix; the Actions API reported 82 entries (21 current files, one Dependabot dynamic workflow and 60 retired registrations absent from `main`). `docs/WORKFLOW-INVENTORY.md` lists all 21 live files and the retired names. `tests/test_workflow_names.py` and `tests/fixtures/workflow_names/` cover bad and good workflow names, an allowlisted live name, a missing reason, a stale entry and an unneeded entry for P56.

Fixed by: added `scripts/check_workflow_names.py` for P56, an empty `.github/workflow-name-allowlist.txt` with format comments, `docs/WORKFLOW-INVENTORY.md`, and the P56 wiring in `scripts/check_all.py`, `.github/workflows/check-workflows.yml`, `scripts/knowledge_check.py`, README, `docs/OPERATIONS.md`, `docs/SERVICE-RUNBOOK.md` and the guard-break report. No workflow file or historical entry was deleted.

Did not work: relying on a manual cleanup list did not stop a new temporary workflow from returning, and adding spent files to an allowlist would preserve the clutter instead of blocking it.

Guard: P56

Prevention (K-72): apply patch bundles through a reviewed branch and pull request, not a temporary workflow on `main`. Never re-add a retired apply/import workflow named in `docs/WORKFLOW-INVENTORY.md`. Keep `.github/workflow-name-allowlist.txt` for live workflows that must keep a matching name, with one line and a one-line reason; a stale, duplicate, unreasoned or unneeded entry fails. Run `python3 scripts/check_workflow_names.py <repo-root> --repo-name KingVacua/<repo>` or `--clones clones`; P56 fails the file or allowlist line with K-72.

## 2026-12-19 - shared-file drift check missed the installer, config template, checker script and self-check template workflow (K-73) - pre-push-audit

Seen: 2026-12-19, when starting the shared-files drift piece on `main` at `705b482`.

Status: closed.

Symptom: the copy drift check was green while shared copies still differed. Fresh clones of all 18 repositories showed 12 stale `.pre-push-audit.conf.example` copies without the Godot lines, 4 repositories with no `.pre-push-audit.conf.example`, 3 repositories with a comment-drifted `.github/workflows/self-check-template.yml`, and `KingVacua/apollyon-core` with no `install.sh`. P10, P21 and P22 stayed green because each rule only looked at the file it already knew.

Cause (K-73): the drift rules were file-specific and no machine-readable list tied each shared file to the repositories that must carry it. A new shared file or a repository that gains or loses a copy sat outside every rule, and no rule flagged a repository that carried a copy missing from the list. K-66 covered only hook drift and K-11 only the self-check template.

Evidence: reading the canonical repo and all 18 clones found 9 shared files with these carrier counts: pre-push hook 18, `install.sh` 18, `.pre-push-audit.conf.example` 18, `scripts/check_workflows.py` 2 (`pre-push-audit` and `StepOne`), `.github/self-check/check_template.py` 4, `scripts/self_check.py` 7, `scripts/heal_missed_schedules.py` 7, `.github/workflows/self-check.yml` 7 and `.github/workflows/self-check-template.yml` 4. `python3 scripts/check_shared_drift.py . --repo-name KingVacua/pre-push-audit --table config/shared-files.json --canonical-dir . --clones /tmp/all-repos-final` reported 21 findings on `main` before the sync: 17 config-example findings (12 stale, 4 missing and the old canonical clone), 3 self-check-template comments and 1 missing installer. `tests/test_shared_drift.py` and `tests/fixtures/shared_files/` prove the unlisted-copy finding and the missing-listed-file finding, and the shipped-table test proves the canonical repository matches the table and the counts above.

Fixed by: added `config/shared-files.json` and `scripts/check_shared_drift.py` (P57), with fixtures and break tests in `tests/test_shared_drift.py` and `tests/fixtures/shared_files/`; promoted the `.pre-push-audit.conf.example` Godot comments from `VacuaInterval-RiftWardens` into the canonical file; wired P57 into `.github/workflows/check-workflows.yml` and the twice-daily copy-drift summary, `scripts/knowledge_check.py`, README, `docs/OPERATIONS.md`, `docs/SERVICE-RUNBOOK.md`, `docs/WORKFLOW-INVENTORY.md` and the guard-break report; regenerated `docs/RUNBOOK.md`; and synced every differing repository in one small PR each. No file was deleted and no check was weakened.

Did not work: relying on a separate file-specific drift rule per shared file left the installer, config template, template checker and self-check template workflow outside every check, and a check that only knows today's list cannot notice an unlisted copy.

Guard: P57

Prevention (K-73): every shared file is one entry in `config/shared-files.json` with its canonical path, copy path, exact or render comparison and the repositories that must carry it. A new shared file or a repository that starts or stops carrying one updates the table in the same change. Run `python3 scripts/check_shared_drift.py <repo-root> --repo-name KingVacua/<repo> --table config/shared-files.json --canonical-dir . --contract contract/contract.json`, or use `--clones clones`; the twice-daily workflow checker runs P57 on every checkout and prints one plain line per difference. Promote stricter local hardening into the canonical copy before syncing and never delete a shared file to silence the rule. When a canonical shared file changes, copy the new bytes to every carrier repository listed for that entry in the same change or before merge, run `python3 scripts/check_shared_drift.py` on fresh clones, and confirm P57 is green on `main`; a stale carrier copy fails P57, as when P86 changed `scripts/heal_missed_schedules.py` on 2026-12-23 while `vacua-site` still held the old copy.

## 2026-12-20 - canonical pre-push hook gained the Godot gate while 17 copies stayed old (K-74) - pre-push-audit

Seen: 2026-12-20, after the shared-files table merged on `main` at `e95059cac5dbe98089f6d6953b61e2ab379636da`.

Status: closed.

Symptom: the canonical `hooks/pre-push-audit.sh` was 32,722 bytes with Gate 6 Godot headless checks while 17 repositories still carried the 29,519-byte copy. The native workflow checker failed P10 on 16 repositories for the old hook, and P57 reported the same hook drift on every carrier repository.

Cause (K-74): the stricter Godot hook landed in `KingVacua/pre-push-audit` without a synchronized copy in every carrier repository. The drift checks run in the canonical workflow checker only after a merge, so the copies stayed old until that run failed.

Evidence: the canonical hook was 32,722 bytes while the 17 carrier copies were 29,519 bytes before the sync. P10 reported the hook drift on 16 repositories and P57 reported it on all 17 non-canonical carriers. Each carrier got one small sync PR; P57 reads `config/shared-files.json` and checks the hook with `hooks/pre-push-audit.sh` as an exact comparison across all 18 repositories.

Fixed by: `KingVacua/pre-push-audit` PR #185 (merge `e95059cac5dbe98089f6d6953b61e2ab379636da`) added the shared-files table and P57; the hook was then synced to all 17 carrier repositories in one PR each, with every PR merged only after its checks passed. No gate was weakened and no shared file was deleted.

Did not work: updating a canonical shared file without syncing its carrier repositories, and relying on P10 only in the canonical workflow checker after merge instead of checking the change before merge.

Guard: P57

Prevention (K-74): when a canonical shared file changes, sync every carrier repository in the same change or update `config/shared-files.json` in the same change, run P57 on fresh clones before merge, and confirm the workflow checker is green on `main` after the merge.

## 2026-12-20 - rehearsal timeout test gave every step a 0.05 second real-time limit (K-75) - pre-push-audit

Seen: 2026-12-20, in `workflow checker` run 50612978553 on `main` at `064de472d4e4855d24eac2c73fbec4981c432534`.

Status: closed.

Symptom: the `workflow checker` step `Test the checker` failed with `FAIL: test_child_timeout_fails_named_step_and_cleanup_runs (test_rehearsal_hardening.RehearsalHardeningTest.test_child_timeout_fails_named_step_and_cleanup_runs) (label='customer')`. The traceback at `tests/test_rehearsal_hardening.py` line 534 showed `self.assertEqual(outcome.get("failed_step"), step)` and `AssertionError: 'first_report' != 'owner_dues'`. The run ended with `Ran 1433 tests in 43.134s` and `FAILED (failures=1)`. Run 50608216437 attempt 2 had `Test the checker` pass with `Ran 1433 tests in 44.619s` and `OK`; its failure was step `Check every repository` with P57 and P10 shared-file drift findings before the sync. Dispatch rerun 50613267471 passed in the same commit 064de472 with no code change. A green run after a red run in the same commit is not proof of a pass.

Cause (K-75): `test_child_timeout_fails_named_step_and_cleanup_runs` called `module.rehearse(step_timeout=0.05)` and mocked only `owner_dues.main` with `sleep(2)`. In `scripts/customer_rehearsal.py`, `owner_dues` runs after `first_report`, and every earlier real step shared the 0.05 second real-time timeout. Under CI load `first_report` took longer than 0.05 seconds and timed out first, so the named failed step was `first_report`. The test also slept for real and asserted `elapsed < 1.5` with `time.monotonic()`. Possible causes checked: (1) real sleeps and wall-clock bounds in the test; (2) one 0.05 second timeout applied to every step, not only the mocked step; (3) delayed `signal.setitimer` delivery under host load; (4) ordering on filesystem timestamps. The failure named `first_report` before the mock ran, so the evidence picks cause 2 with cause 1.

Evidence: run 50612978553 failed at the assertion `AssertionError: 'first_report' != 'owner_dues'`, while `owner_dues` is mocked after `first_report` in `scripts/customer_rehearsal.py`; the test passed locally 3 times and passed on dispatch 50613267471 in the same commit. After the fix, the targeted test passed under load and `scripts/repeat_tests.py` ran the full suite 20 times in a row on Python 3.12 and 20 times on Python 3.11 with a parallel busy loop and zero failures. `tests/test_test_timing.py` covers P58 with raw sleep, wall-clock measurement, documented exception, missing reason and canonical-test break tests.

Fixed by: made `tests/test_rehearsal_hardening.py` deterministic by sending `SIGALRM` with `os.kill(os.getpid(), signal.SIGALRM)` in the mocked step instead of sleeping 2 seconds, using a wide `step_timeout=10` so earlier real steps cannot hit a tiny limit, and removing the wall-clock `elapsed < 1.5` assertion while keeping the failed step, timeout message and cleanup checks. Added `scripts/repeat_tests.py` with default 20 full-suite runs, `scripts/check_test_timing.py` (P58) with `tests/test_test_timing.py`, wired P58 into the test suite (`tests/test_test_timing.py`), which runs in the existing `Test the checker` step and the pre-push audit, so no separate workflow step is needed, updated `README.md`, `docs/OPERATIONS.md`, `docs/SERVICE-RUNBOOK.md`, `scripts/knowledge_check.py`, the guard-break report and regenerated `docs/RUNBOOK.md`. No check was weakened, deleted or skipped.

Did not work: a green rerun in the same commit did not prove the test fixed; the dispatch rerun passed before any code change. Keeping the 0.05 second real-time limit and sleeping 2 seconds kept the test tied to host load.

Guard: P58

Prevention (K-75): tests must not use raw `time.sleep` calls or wall-clock bounds; use a fake clock, an injected timeout or a signal that the test delivers itself. Run `python3 scripts/check_test_timing.py . --repo-name KingVacua/pre-push-audit` and `python3 scripts/repeat_tests.py` (default 20 full runs, under load when changing timeout or signal code) on Python 3.12 and 3.11 before merge. A green run after a red run in the same commit is not proof of a pass: require repeated green runs and a green `workflow checker` dispatch on `main`.

## 2026-12-20 - red run then green on the same commit was not recorded as a flake (K-76) - pre-push-audit, all repos

Seen: 2026-12-20, after `main` at `20d73743` showed two same-commit red-then-green groups in the newest completed main runs of the 18 contract repos.

Status: closed.

Symptom: a red run that went green on the same commit disappeared into history, so nobody could tell a broken build from a flaky test. `workflow checker` run 50612978553 failed at `test_rehearsal_hardening.RehearsalHardeningTest.test_child_timeout_fails_named_step_and_cleanup_runs` with `AssertionError: 'first_report' != 'owner_dues'` on commit `064de472d4e4855d24eac2c73fbec4981c432534`, and run 50613267471 passed on the same commit. Run 50524390787 failed in step `Check every repository` on commit `af8f37bb1b7d8574ba3ea844a9baf2e83643cde7`, and run 50525215744 passed on the same commit.

Cause (K-76): the repository had no ledger for a failed run followed later by a success of the same workflow on the same commit. The commit did not change, so the red run was a flake, not a break, and the green run was not a fix. Without a ledger, both runs disappeared into history and the same commit could be called broken or fixed depending on which run was read.

Evidence: run 50612978553 failed at `AssertionError: 'first_report' != 'owner_dues'` at 2026-12-20T10:23:32Z and run 50613267471 passed at 2026-12-20T10:26:35Z, both on commit `064de472d4e4855d24eac2c73fbec4981c432534` and workflow `workflow checker`; run 50524390787 failed at 2026-12-19T18:35:02Z and run 50525215744 passed at 2026-12-19T18:43:00Z, both on commit `af8f37bb1b7d8574ba3ea844a9baf2e83643cde7` and workflow `workflow checker`. Both rows are in `plans/knowledge/flakes.json`. `tests/test_flake_ledger.py` and `tests/fixtures/flake_ledger/` cover the same-commit flake, a plain recovery after a fix commit, an old red run on an older commit, and a workflow that failed twice then passed.

Fixed by: added `scripts/flake_ledger.py` to read the newest main runs for one repo or `--all-repos` through `contract/contract.json`, group them by commit and workflow, record each same-commit failed-then-success group in `plans/knowledge/flakes.json` with run ids, first failure time, later success time, minutes lost, failing Python test and assertion line, and status `open` or `closed` after 20 later-commit runs without the same flake. Added `tests/test_flake_ledger.py` with recorded fixtures and four break tests, `.github/workflows/flake-ledger.yml` as a weekly Tuesday 10:05 UTC schedule with `workflow_dispatch` and read access to runs and logs, and the flake summary line (flakes, repeats, worst test) in `scripts/ecosystem_report.py`. One owner-visible issue titled `Flaky checks in the last 30 days` is updated in place and opened only when a test flaked twice or more in the last 30 days. No check was weakened and the nightly checker was not changed.

Did not work: treating a green rerun on the same commit as a fix, or reading an old red run on an older commit as a live break, hid the real cause and gave two wrong answers about one commit.

Guard: P68

Prevention (K-76): a red run followed by a success of the same workflow on the same commit is a flake; the code did not change, so never report it as a break and never close it as a fix. Record it in `plans/knowledge/flakes.json` with one row per commit and workflow, and close an open row only after 20 runs on a later commit without the same test flaking again. Run `python3 scripts/flake_ledger.py --all-repos --contract contract/contract.json` and `python3 -m unittest tests.test_flake_ledger -v` after changing the ledger, and keep the weekly ecosystem report line current. P68 keeps the flake script, ledger and scheduled workflow wired in a checkout with `contract/contract.json`; run `python3 scripts/check_flake_guard.py . --repo-name KingVacua/pre-push-audit` after changing any of them.

## 2026-12-20 - test waited on real time inside a tight or shared step timeout (K-77) - pre-push-audit, all repos

Seen: 2026-12-20, when building P59 after the K-75 flake and K-76 flake ledger on `main`.

Status: closed.

Symptom: a test that waits on real time inside a tight or shared step timeout passes on a fast machine and fails on a loaded CI runner because a different step reaches the deadline first. The known example is the K-75 run, where one `step_timeout=0.05` applied to every step while one mocked step slept 2 seconds and `first_report` timed out before the mocked step ran. The same shape can return in any repository's tests because no check compares test waits with step timeouts.

Cause (K-77): P58 banned raw sleeps and wall-clock measurements in this repository's tests, but no rule checked the relationship between a test's wait and its step timeout. A real sleep or an unbounded subprocess under a step timeout below 1 second, or one timeout applied to all steps while a step sleeps, can flake under CI load. Possible causes checked: (1) an absolute ban on sleeps alone, which P58 already covers and which misses other repositories; (2) a rule that also reads step timeouts and flags tight deadlines and shared timeouts next to real waits; (3) replacing the real sleep in this repository's tests. The class-level gap is cause 2, and this repository's remaining real sleep was cause 3.

Evidence: `tests/fixtures/time_fragility/short_sleep/` fails P59 for `time.sleep(2)` under `step_timeout=0.05`, `short_subprocess/` fails for `subprocess.run` under `step_timeout=0.2`, and `shared_timeout_sleep/` fails for `step_timeout=5` while a step sleeps; `clean_timeout/` passes with a signal and a subprocess bounded below its step timeout. `tests/test_check_time_fragility.py` has 8 passing tests covering each fixture, the default and overridden threshold, JSON output, CLI exit codes, `--all-repos` contract scanning, and the canonical repo. The read-only scan `python3 scripts/check_time_fragility.py --all-repos --contract contract/contract.json --json` checked all 18 contract repos, 257 Python test files, and found 0 P59 findings; the per-repo result is in `plans/knowledge/time-fragility-scan.md`. The only remaining real sleep in this repository's tests, `tests/test_red_runs_hardening.py` line 635, was replaced by a subprocess wrapper that injects a fixed `datetime` clock, and the two CLI outputs remain byte-identical.

Fixed by: added `scripts/check_time_fragility.py` for P59 with `--threshold` (default 1 second), `--json`, and `--all-repos --contract contract/contract.json [--clones DIR]`; added the three failing fixtures, the clean fixture and `tests/test_check_time_fragility.py`; replaced the real sleep in `tests/test_red_runs_hardening.py` with an injected fake clock; wired P59 into `.github/workflows/pre-push-audit.yml` as its own step and into the nightly `workflow checker` through its existing `Test the checker` step (`tests/test_check_time_fragility.py` checks this repository); updated `scripts/knowledge_check.py`, `README.md`, `docs/OPERATIONS.md`, `docs/SERVICE-RUNBOOK.md`, the guard-break report, and regenerated `docs/RUNBOOK.md` and `reports/no-automated-guard.md`. No other repository was edited and no existing check was weakened.

Did not work: relying only on P58 catches raw sleeps in this repository but not the tight-timeout relationship or other repositories; scanning only this repository would miss the cross-repo state; raising the threshold or allowing a marker would weaken the guard; treating a bounded subprocess as unbounded would flag a safe test.

Guard: P59

Prevention (K-77): never wait on real time inside a test whose step timeout is under 1 second or share one tight step timeout across steps while a step sleeps. Use a fake or injected clock, an injected timeout, or a signal that the test delivers itself, and give a sleeping step its own timeout. Run `python3 scripts/check_time_fragility.py . --repo-name KingVacua/pre-push-audit` after changing a test timeout, wait or subprocess call, and run `python3 scripts/check_time_fragility.py --all-repos --contract contract/contract.json` for a read-only cross-repo scan. P59 fails the shape with the file, line, sleep or subprocess, timeout and K-77.

## 2026-12-20 - cross-repo schedule clash found only after both merges turned main red (K-78) - pre-push-audit, vacua-site

Seen: 2026-12-20, after `KingVacua/vacua-site` PR #88 merged at `4b269db` and `KingVacua/pre-push-audit` PR #192 merged at `cef117f`.

Status: closed.

Symptom: the workflow checker on `main` at `cef117f` failed in step `Check every repository` with `KingVacua/vacua-site/.github/workflows/live-watch.yml:7: P17 ... starts at the same minute as .github/workflows/audit-poll.yml (`*/15 * * * *`)`. The pre-push-audit PR checks were green, and the vacua-site PR did not run the canonical cross-repo checker before merge.

Cause (K-78): the canonical checker ran only on main clones after merge, so a schedule minute clash inside a repository was found only after both changes were on main. An open pull request had no pre-merge canonical run against its changed workflow and config files, so main could turn red after two separate merges even when each repository's own check looked green.

Evidence: `.github/workflows/check-workflows.yml` run `50629485390` on `main` head `cef117f` failed at `Check every repository` after vacua-site PR #88 added `.github/workflows/audit-poll.yml` with cron `*/15 * * * *` beside `live-watch.yml` with the same cron. The recorded fixtures `tests/fixtures/pr_preflight/clashing_schedule` (adds audit-poll to a repo with live-watch), `clean_pr`, `required_setting_missing_manifest` (Dependabot GitHub Actions setting with no workflow manifest), `moved_schedule`, `no_workflow_change`, `ledger_drop_out` and `api_failure` cover P17, P51, a main schedule moved after the PR, a no-workflow-change PR, a closed PR dropping out of the issue and a plain API failure; `tests/test_pr_preflight.py` has 8 passing tests, including the single-issue update and retained rows when a repository cannot be read.

Fixed by: added `scripts/pr_preflight.py` to fetch each open PR's changed files with the GitHub API, apply the workflow and config patches to a scratch copy of fresh main, run the canonical checker the same way the workflow checker does, compare against fresh main and print only new findings with file and line (exit 1 on findings); added recorded fixtures and `tests/test_pr_preflight.py`; added `.github/workflows/pr-preflight.yml` on schedule `56 */6 * * *` and `workflow_dispatch` to scan every open PR in all 18 contract repos and keep one owner issue titled `Open pull request preflight findings` updated in place, with PR link, finding and last-seen UTC day; updated `README.md`, `docs/OPERATIONS.md`, `docs/SERVICE-RUNBOOK.md`, `docs/WORKFLOW-INVENTORY.md` and the operations test counts; regenerated `docs/RUNBOOK.md` and `reports/no-automated-guard.md`. No other repository was edited and no check was weakened.

Did not work: relying on a post-merge scan of main catches the clash only after the second merge and makes main red; running a repository's own checks misses the canonical rules from this repository; treating an API failure or a conflict as clean would hide open PRs that cannot be checked; opening a new issue per run would scatter the ledger.

Guard: P67

Prevention (K-78): before merge, run `python3 scripts/pr_preflight.py <owner>/<repo> <pr-number>` or let `.github/workflows/pr-preflight.yml` run every 6 hours and by hand across all open PRs in `contract/contract.json`. Read the one issue titled `Open pull request preflight findings` for each PR link, finding and last-seen day; a merged or closed PR drops out on the next run. Fix the PR before merge when it adds a canonical finding such as P17, P51, P57 or P23. Never push, comment on another repository or merge from the preflight workflow, and never mark a repository clean after an API failure or patch conflict. P67 keeps the scheduled preflight workflow and script wired in `KingVacua/pre-push-audit` and fails when the script is missing or empty, the workflow is missing, the schedule trigger is gone or the job stops running `scripts/pr_preflight.py --all-repos`. Run `python3 scripts/check_preflight_guard.py . --repo-name KingVacua/pre-push-audit` after changing either file.

## 2026-12-20 - ecosystem schedule minute map missing before a pull request (K-79) - pre-push-audit, all 18 repos

Seen: 2026-12-20, after the pre-merge preflight landed on `main` at `39d7808`.

Status: closed.

Symptom: no script mapped every scheduled workflow's UTC `(hour, minute)` firing pairs across the 18 contract repositories, so a crowded minute or a clash could sit on `main` until the twice-daily workflow checker cloned the repositories. The first live `scripts/schedule_map.py` run found 1 clash across the 18 repositories: in this repository, `.github/workflows/heartbeat.yml` (`2,17,32,47 * * * *`) and `.github/workflows/schedule-reliability.yml` (`17 6 1 * *`) share 06:17 UTC. P17 did not catch that pair because its fixed eight-day window did not include day 1, and P17 needs a checkout, so it cannot show the ecosystem map before a PR exists. `KingVacua/vacua-site` showed no clash on the first run after its `audit-poll.yml` moved off the shared `*/15` minute.

Cause (K-79): schedule collision checking was per checkout and per day window, with no read-only API map of every contract repository's expanded cron `(hour, minute)` set and no per-repository busiest-minute table. A crowded minute or a pair on different day fields stayed invisible until a workflow checker run cloned the repositories.

Evidence: `python3 scripts/schedule_map.py` on 2026-12-20 made one tarball API call per repository with a 30 second timeout and 32 MiB cap and reported 1 clash, 0 parse errors and 0 API errors across 18 repositories. Fixtures in `tests/fixtures/schedule_map/` cover a clash, a clean repository, a step value, a range, an unparsable file and an API failure; `tests/test_schedule_map.py` covers them, one API call per repository, `--repo`, `--json` and the canonical checker wiring. `docs/SCHEDULE-MAP.md` documents rule P60 and its output.

Fixed by: added `scripts/schedule_map.py` for P60, wired `schedule_map.check_repo` into `scripts/check_all.py` so the workflow checker runs P60 on every checkout, added P60 to `scripts/knowledge_check.py`, README, `docs/SCHEDULE-MAP.md`, `docs/OPERATIONS.md`, `docs/SERVICE-RUNBOOK.md` and the guard-break report, and moved this repository's `schedule-reliability.yml` from `17 6 1 * *` to `18 6 1 * *` with its operations local time updated to 00:18. P17 was not changed. No other repository's workflows were edited and no check was weakened.

Did not work: relying only on P17 per checkout leaves a minute collision invisible until a clone runs and can miss pairs that share hour and minute on different day fields; editing other repositories' workflows to clear the map would hide the finding instead of reporting it; treating an unparsable file or a failed API call as clean would make the map lie.

Guard: P60

Prevention (K-79): before adding or changing a workflow schedule, run `python3 scripts/schedule_map.py` across the 18 contract repositories and `python3 scripts/schedule_map.py --repo KingVacua/<repo>` for one repository; use `--json` for the ledger. Pick a minute absent from the busiest-minute table, not only one absent from the same day. A workflow with a different day field still shares an `(hour, minute)` pair, so move it off every `:17`-style heartbeat minute too. Fix clashes in this repository and report clashes in other repositories; never edit another repository's workflows to make the map pass and never edit `KingVacua/vacua-site`. Always print and fail on an unparsable file or API failure, and never treat an error as clean. P60 runs locally in `scripts/check_all.py` for every checkout in the workflow checker, while P17 stays in place. `scripts/pr_preflight.py` shares the one `schedule_map.scan_local_repo()` implementation before merge and prints one plain line with repo, PR, both workflow files, minute and both cron lines for a new or moved clash; a PR that removes a clash is not a finding.

## 2026-12-20 - dead or always-failing scheduled workflow stayed silent (K-80) - pre-push-audit, all 18 repos

Seen: 2026-12-20, after the preflight and schedule map landed on `main`; judgement tightened the same day after the first live scan.

Status: closed.

Symptom: a scheduled workflow could stop running, or fail every run, and nothing reported it until someone opened the Actions page. The uptime sweep only reads runs that exist, P17 only checks cron clashes in one checkout, P26 only reads freshness for one checkout during the nightly checker, and neither has a FAILING state, a last-success time or an all-repo health line. The first P61 live scan exposed the second half of the problem: tight thresholds called GitHub queue delay STALE and called a weekly job NEVER RAN before its first scheduled day, so the daily scan would be red for no reason.

Cause (K-80): no read-only sweep read the run history of every workflow with an `on: schedule:` cron in all 18 contract repos, compared the last run with the expected interval plus scheduler grace from the cron, checked the last three conclusions and reported `OK`, `STALE`, `FAILING`, `NEVER RAN` or `UNKNOWN` on one plain line. A dead or always-failing schedule could stay quiet indefinitely; after the first P61 build, a tight threshold and a missing first-commit check made normal GitHub scheduler delay look like a break and left no way to explain a known quiet job.

Evidence: `scripts/schedule_health.py` reuses `schedule_map`'s cron expansion through `parse_cron` and `expand_field` instead of copying it, makes one bounded list-runs call per workflow on `main` (`per_page=5`, no pagination, 10 second timeout, one short 0.5 second retry on 429/5xx/network errors), and makes one bounded cached commit lookup per workflow file only when no run exists. `STALE` means silence older than 2 expected gaps plus 1 hour grace, never less than 2 hours grace for gaps of 1 hour or under (so a 15 minute job is STALE after 2 hours 30 minutes). `NEVER RAN` compares the last scheduled time before now from the cron expansion with the file's first commit date on `main`; a weekly job is OK before its first scheduled day. `contract/schedule-health-allow.json` hides known and explained quiet jobs from state counts and the exit code, ends plain output with a line giving the hidden count and each reason, and fails an entry with no reason, a missing workflow, a different state or a workflow that now reports OK. The script prints one plain line per scheduled workflow with repo, workflow, cron, expected gap, last run time, last success time and state, prints a plain line for an unparsable cron or API failure and never treats one as clean, exits 1 on visible `STALE`, `FAILING`, `NEVER RAN`, `UNKNOWN`, allow-list or other errors, and supports `--json`, `--repo` and `--allow-list`. Fixtures in `tests/fixtures/schedule_health/` cover `ok`, `stale`, `late_within_grace`, `late_outside_grace`, three failures in a row, `never_ran`, `weekly_not_due`, API error, manual-only workflow excluded, unparsable cron and the allow-list cases; `tests/test_schedule_health.py` covers all of them plus the shared expansion, stale grace thresholds, the cached first-commit lookup, the request shape and timeout, retry and canonical checker wiring. `docs/SCHEDULE-HEALTH.md` documents rule P61.

Fixed by: added `scripts/schedule_health.py` for P61; wired `schedule_health.check_findings` into `scripts/check_all.py` when a token is available; added P61 to `scripts/knowledge_check.py`, README, `docs/SCHEDULE-HEALTH.md`, `docs/OPERATIONS.md`, the scheduled counts and guard-break report; added `.github/workflows/schedule-health.yml` to run the 18-repo scan daily with the built-in `GITHUB_TOKEN` and by hand; and added `contract/schedule-health-allow.json` with the three known quiet entries, then removed the `VacuaInterval-GraphicNovel` `canon-drift.yml` entry once the corrected first-run rule reported it OK. P17, P26 and P60 were not changed. No other repository's workflows were edited and no check was weakened.

Did not work: relying only on the uptime sweep misses runs that never exist; relying only on a per-checkout freshness check has no all-repo health line, no FAILING state and no last-success time; treating an API error or unparsable cron as clean would make the scan lie; requiring a new secret would leave the scan unrun until someone configured it, so the cloud workflow uses the built-in token; using 2 expected gaps with no grace called ordinary GitHub queue delay STALE and treating every empty run list as NEVER RAN flagged a weekly job before its first scheduled day.

Guard: P61

Prevention (K-80): after changing a scheduled workflow or its cron, run `python3 scripts/schedule_health.py` across the 18 contract repos or `python3 scripts/schedule_health.py --repo KingVacua/<repo>` for one repo, and use `--json` for the ledger. Check each plain line for repo, workflow, cron, expected gap, last run and last success; a visible STALE, FAILING, NEVER RAN or UNKNOWN line fails the scan and must be fixed or reported, never edited away in another repository. Do not call scheduler delay STALE: keep the 1 hour grace and the 2 hour minimum grace for gaps of 1 hour or under. Do not call a new workflow NEVER RAN before its first scheduled time after it landed on `main`; use the shared cron expansion and first commit date. A manual-only workflow has no schedule and is excluded; a new cron that the expansion cannot read prints a plain line and fails. Use `contract/schedule-health-allow.json` only for a known and explained quiet job with repo, workflow, state and a one-line reason; remove an entry when the workflow becomes healthy, because a healthy allowed entry fails. `.github/workflows/schedule-health.yml` runs the full scan daily with the built-in `GITHUB_TOKEN` and by hand, and `scripts/check_all.py` runs P61 on each checkout when a token is available. P17, P26 and P60 stay in place.

## 2026-12-20 - GitHub dropped scheduled runs for three active workflows (K-81) - KingVacua/Stocks-Financial, pre-push-audit

Seen: 2026-12-20 at about 16:41 UTC, in the fresh P61 schedule-health scan after the K-80 grace and allow-list fix on `main` at `4866fd0`.

Status: closed.

Symptom: the scan showed 3 visible `STALE` workflows with no failed or cancelled run in the stopped window. `KingVacua/Stocks-Financial` `.github/workflows/self-check.yml` last ran at 2026-12-20T12:01:52Z (run 50622432707, `schedule` event, head `5aa60ddf`, success) and had no later run. `KingVacua/pre-push-audit` `.github/workflows/self-check.yml` last ran at 2026-12-20T13:50:35Z (run 50633567933, `schedule` event, head `cef117f1`, success), and its run before that was 2026-12-20T07:54:00Z, a gap of about 6 hours. `KingVacua/pre-push-audit` `.github/workflows/heartbeat.yml` last ran at 2026-12-20T13:50:47Z (run 50633588971) as a `workflow_dispatch`, not a schedule; its last `schedule` run was 2026-12-20T12:44:13Z (run 50626776797). At 16:41 UTC the self-check runs were 4h40m and 2h51m old against a 2h30m `STALE` threshold, and heartbeat was 2h51m old.

Cause (K-81): GitHub Actions delayed and dropped queued scheduled runs under scheduler load. The workflows were active and their crons were valid; the run history had no failure or cancellation because GitHub never created those runs. Possible causes checked: (1) cron mismatch between what `schedule_health` reads and what GitHub honours; (2) the workflow is disabled on GitHub; (3) GitHub drops or delays scheduled runs under load; (4) 15 or more scheduled workflows exceed what GitHub queues; (5) same-minute schedule clashes crowd out a workflow. Evidence rejects 1, 2, 4 and 5 and supports 3.

Evidence: cron mismatch is ruled out because both `self-check.yml` files have one `on.schedule` list with the 15-minute cron `9,24,39,54 * * * *` plus the monthly keepalive `7 4 1 * *`, `heartbeat.yml` has one `on.schedule` list with `2,17,32,47 * * * *`, and the API run objects for the last runs are `schedule` events on those workflows; `schedule_map.scan_local_repo` finds 0 clashes, 0 parse errors and a busiest minute of one workflow. Disabled state is ruled out because the GitHub API reports `state: active` for pre-push-audit self-check (workflow id 454258480), heartbeat (id 453997466) and Stocks-Financial self-check (id 456234485); Actions is enabled with `allowed_actions: all` in both repos, both repos are public and not forks, and both have default workflow permissions `read`. The queue cap is ruled out because pre-push-audit has 18 scheduled workflows and still runs its schedule when GitHub delivers it, while Stocks-Financial has only one scheduled workflow (`self-check`) and also stopped; same-minute clashes are ruled out by the 0-clash map. GitHub's official Actions schedule documentation states that `schedule` events can be delayed during high-load periods and that queued jobs can be dropped when load is high. Multiple unrelated repositories' scheduled runs stopped between about 14:20 and 16:04 UTC, and both repos had sparse schedule deliveries (22 self-check runs in total) with no red run. Stocks-Financial is different from pre-push-audit in one way: it has only one scheduled workflow, `self-check` itself, so it has no sibling workflow to dispatch it; its 11 other API workflow entries are non-scheduled helpers with no `schedule` trigger. That is a structure difference, not a different cause, and no GitHub setting blocks it.

Fixed by: added `scripts/heal_own_schedules.py` (P62) and `.github/workflows/heal-schedules.yml`, which runs every 30 minutes at :12 and :42 UTC and by hand with `dry_run`. The healer reads the local schedule map through `schedule_map.scan_local_repo`, checks each scheduled workflow's newest completed `main` run, dispatches a workflow only when its last run is older than its expected cron gap, refuses every repository except `KingVacua/pre-push-audit`, never dispatches itself, keeps a 60-minute cooldown per workflow in the shared `status/heal.json` key `heal|<repo>|<workflow file>`, prints plain lines, and creates or updates one issue titled `Missed schedule healing` with marker `<!-- schedule-heal-summary -->` in place only when it heals something. The new script is separate from the existing canonical `scripts/heal_missed_schedules.py`, which is copied to seven repositories and locked by P22/P57, so this repository did not need edits in another repository. Added `tests/test_heal_own_schedules.py` with tests for healing one missed job, skipping a job inside its gap, refusing a second dispatch inside the hour and refusing a repo it does not own, plus P62 break tests. Wired P62 into `scripts/check_all.py`, `scripts/knowledge_check.py`, README, `docs/OPERATIONS.md`, `docs/WORKFLOW-INVENTORY.md`, the guard-break report and regenerated `docs/RUNBOOK.md`. P61 grace and thresholds were not loosened, and no other repository was edited.

Did not work: a cron mismatch, disabled workflow or same-minute clash would each have shown in the API state, workflow file or schedule map and did not; treating this as a pre-push-audit queue cap fails because Stocks-Financial has only one scheduled workflow and also stopped; raising the P61 threshold or loosening grace would hide the stale jobs instead of restoring their runs; editing Stocks-Financial or the other carriers of the shared healer was forbidden and would break P22/P57; relying on the self-check healer alone repeats the failure because self-check itself is one of the dropped workflows.

Guard: P62

Prevention (K-81): when a scheduled workflow is `STALE` with no failed or cancelled run, check its API `state`, its cron in `schedule_map` and the official GitHub scheduler note before changing thresholds. Do not loosen P61 or raise the schedule-health threshold for a dropped run; keep the cure in the shared `.github/workflows/heal-schedules.yml` and `scripts/heal_missed_schedules.py --own-repo`, every 30 minutes, with the 60-minute cooldown, dry-run flag, plain lines, own-repository guard and in-place summary issue. Run `python3 scripts/heal_missed_schedules.py --own-repo --repo KingVacua/pre-push-audit --dry-run` before changing the healer, and keep all four safety tests and the P62 break tests. Never dispatch another repository from this healer. The schedule-fix extension for every self-check repository is in K-82.


## 2026-12-20 - own-repo healer covered only one repository and no guard required it elsewhere (K-82) - pre-push-audit, all seven self-check repos

Seen: 2026-12-20 after the P61 scan and PR #201 showed the repo-local healer restarted three quiet jobs only in `KingVacua/pre-push-audit`.

Status: closed.

Symptom: `KingVacua/Orca`, `KingVacua/Stocks-Financial` and `KingVacua/VacuaInterval-Canon` stayed `STALE` with a 15-minute `self-check.yml` and no sibling scheduled workflow that could dispatch it. The working own-repo healer lived in `scripts/heal_own_schedules.py` and was wired only in `pre-push-audit`; the shared `.github/self-check/heal_missed_schedules.py` copy had the old cross-repo self-check step with no dry-run, no summary issue, and no own-repo mode. No guard required `heal-schedules.yml` beside `self-check.yml` or checked that the healer cron minute was free in each repository.

Cause (K-82): the schedule healer was duplicated as a repo-local script instead of one shared file with an own-repo mode, and the shared-files table listed the old healer script but not the healer workflow. The previous cron `12,42 * * * *` also clashed with `KingVacua/VacuaInterval` `read-write-governance-observer.yml` (`12,42 * * * *`), so copying it without a map check would create a minute clash. A repository carrying `self-check.yml` had no check that the healer workflow was present and clash-free.

Evidence: `schedule_map.scan_local_repo` on the seven cloned self-check repositories found 0 clashes and 0 parse errors before the change and showed the old `:12/:42` pair used by `VacuaInterval` `read-write-governance-observer.yml`; `:01` and `:31` were unused in all seven repositories (Orca 5 workflow files, Stocks-Financial 1, VacuaInterval 9, VacuaInterval-Canon 1, automations 3, pre-push-audit 19, vacua-bridge 1). The seven repositories with a 15-minute `self-check.yml` are `Orca`, `Stocks-Financial`, `VacuaInterval`, `VacuaInterval-Canon`, `automations`, `pre-push-audit` and `vacua-bridge`. `Stocks-Financial`, `VacuaInterval-Canon` and `vacua-bridge` have no other scheduled workflow, so without a sibling healer a missed `self-check` has no in-repo way to restart; Orca has `heartbeat.yml` at 13 */6, automations has `scheduled-job.yml` and `complexity.yml`, VacuaInterval has eight other scheduled workflows, and pre-push-audit has a local healer. Tests in `tests/test_heal_own_schedules.py` cover the four safety rules, P62 break cases and P63 missing-healer, clash and clean cases; `tests/test_heal_missed_schedules.py` keeps the old cross-repo self-check mode covered.

Fixed by: added `--own-repo` mode to the shared `scripts/heal_missed_schedules.py` and kept the old default mode for the self-check step; the own-repo mode heals only `GITHUB_REPOSITORY`, refuses a different `--repo`, applies the expected-gap skip rule, never dispatches itself, keeps the 60-minute cooldown in `status/heal.json`, supports `--dry-run`, prints a checked/dispatched/skipped line and writes one in-place `Missed schedule healing` issue. Replaced `.github/workflows/heal-schedules.yml` with the shared workflow at `1,31 * * * *`, which runs `.github/self-check/heal_missed_schedules.py --own-repo` with the built-in `GITHUB_TOKEN`; added the workflow to `config/shared-files.json` as `heal-workflow` across all seven self-check repositories; added rule P63 in `scripts/check_heal_workflow.py`, wired it into `scripts/check_all.py` and `scripts/knowledge_check.py`, updated README, OPERATIONS, WORKFLOW-INVENTORY and the guard-break report, and kept P61 unchanged. Synced all seven carriers through carrier-repo pull requests using the shared-files table; reported each changed repository and any unreachable repository in the R-next report. No check was weakened and no other repository was edited by hand.

Did not work: keeping a separate repo-local healer left Orca, Stocks-Financial and VacuaInterval-Canon uncovered; copying the old `:12/:42` cron into VacuaInterval would clash with its observer workflow; asking Jermont to dispatch a stale workflow by hand puts the chore back on him and does not stop the next quiet schedule; loosening P61 or hiding the stale jobs with an allow-list entry would hide the fault instead of healing it.

Guard: P63

Prevention (K-82): every repository that carries `.github/workflows/self-check.yml` must also carry `.github/workflows/heal-schedules.yml` and `.github/self-check/heal_missed_schedules.py`, synced through `config/shared-files.json` with P57/P22 drift checks. Before changing a healer cron, run `python3 scripts/schedule_map.py` across the contract repositories and `python3 scripts/schedule_map.py --repo KingVacua/<repo>` for each self-check repository, and choose a minute no other workflow uses in any of them; keep the shared cron at two firings per hour with no gap over 30 minutes. Run `python3 scripts/check_heal_workflow.py <repo-root> --repo-name KingVacua/<repo>` and `python3 scripts/check_all.py <repo-root> --repo-name KingVacua/<repo> --skip-p25 --skip-p26` after any workflow or shared-file change. Never disable P63, never remove the `--dry-run` flag or the 60-minute cooldown, never let the own-repo mode dispatch a repository other than `GITHUB_REPOSITORY` or dispatch itself, and never dispatch another repository's workflows from `pre-push-audit`. Keep the old cross-repo self-check mode intact for the shared `self-check.yml` step.

## 2026-12-20 - self-check dispatches were cancelled by a shared job concurrency group (K-83) - all seven self-check repos

Seen: 2026-12-20 at about 21:15-21:28 UTC, when own-repo healers dispatched `self-check.yml` in the seven self-check repositories and the dispatches ended `cancelled` (or `failure` in one repository) even though the check job succeeded.

Status: closed.

Symptom: the newest run on `main` in `KingVacua/Stocks-Financial` was `self-check` run `50682253300` (https://github.com/KingVacua/Stocks-Financial/actions/runs/50682253300), event `workflow_dispatch`, conclusion `cancelled` at 2026-12-20T21:27:53Z, dispatched at 21:27:52Z by heal run `50682237560` and recorded in issue #20 as `self-check.yml (self-check) | 50m | 15m | dispatched on main`. `KingVacua/vacua-bridge` run `50680950453` (https://github.com/KingVacua/vacua-bridge/actions/runs/50680950453) was also `workflow_dispatch` and `cancelled` at 21:15:40Z after heal run `50680930242` and issue #19 recorded the dispatch at 21:15:38Z. In both runs the `Self-check and heal` job succeeded (`156390287681` in Stocks-Financial, `156386177328` in vacua-bridge) while the `Monthly keepalive` job (`156390288116` / `156386177015`) was `cancelled` with `runner_id` 0, `steps` `[]` and created and completed in the same second. The same dispatch pattern was cancelled or failed in all seven carriers (`Orca` `50681938449`, `VacuaInterval` `50682141690`, `automations` `50682256574`, `pre-push-audit` `50681112661` all `workflow_dispatch` `cancelled`; `VacuaInterval-Canon` `50681810960` `workflow_dispatch` `failure`), while their scheduled `self-check` runs succeeded.

Cause (K-83): in `.github/workflows/self-check.yml` the `check` job (line 43) and the `keepalive` job (line 136) both have an `if:` that includes `github.event_name == 'workflow_dispatch'`, and both jobs use the same job-level concurrency group `status-writers-main` with `cancel-in-progress: false` (lines 48-50 and 139-141). A healer dispatch is a `workflow_dispatch`, so both jobs start in the same run and request the same job concurrency group. GitHub keeps one job in progress and cancels the other pending job in that group even when `cancel-in-progress: false`; the cancelled `Monthly keepalive` job makes GitHub set the whole workflow run to `cancelled` while `Self-check and heal` is `success`. Route 1 was only partly true: top-level and job-level `cancel-in-progress` are `false` (lines 25, 50 and 141), so no setting is `cancel-in-progress: true`; the cancellation comes from two jobs in one workflow sharing a job concurrency group on the same dispatch event. Route 2 is also real: `heal_missed_schedules.py` queried `/actions/workflows/{file}/runs?branch=main&status=completed&per_page=1`, and `_newest_run` skipped any run whose status was not `""` or `"completed"`, so a queued or in-progress run was invisible and the healer could dispatch a duplicate while a run waited. Route 3 is ruled out: the dispatched run started its `Self-check and heal` job and all 7 steps succeeded in the Stocks-Financial and vacua-bridge runs.

Evidence: pre-fix `scripts/heal_missed_schedules.py` `_newest_run` lines 732-747 (`if status is not None and str(status).strip() not in ("", "completed"): continue`) and the `runs_path` query at lines 807-808 (`?branch=main&status=completed&per_page=1`), plus workflow lines 43 and 136 (dispatch condition) and lines 48-50 and 139-141 (shared `status-writers-main` job concurrency). Job API data for runs `50682253300` and `50680950453` shows `Self-check and heal` `success` with 7 steps and `Monthly keepalive` `cancelled` with 0 steps and no runner. A scheduled `self-check` run on `Orca` head `c3c087f8` (`50685449995`, `schedule`, `success` at 21:58:38Z) and on `VacuaInterval-Canon` head `44358640` (`50684937428`, `schedule`, `success` at 21:53:30Z) passed because only the scheduled check job was active, not because the dispatch path was healthy.

Fixed by: changed the `keepalive` job condition in the canonical self-check template `scripts/self_check.py` to `github.event.schedule == '{keepalive_cron}'` only, so a `workflow_dispatch` runs only the `check` job and the two jobs no longer collide in `status-writers-main`; re-rendered `.github/workflows/self-check.yml` and synced the template, healer script and workflow through `config/shared-files.json` to all seven self-check repositories. Changed `scripts/heal_missed_schedules.py` to read `?branch=main&per_page=10` without the `status=completed` filter and to skip a workflow whose newest run is `queued` or `in_progress` (and other active statuses) before the gap check, in both own-repo and legacy modes. Added regression tests for queued and in-progress skipping and for a completed-only query in `tests/test_heal_own_schedules.py`, added a rendered-workflow no-cancel test in `tests/test_self_check.py`, added rule P64 in `scripts/check_workflow_shape.py` with break tests in `tests/test_workflow_shape.py` forbidding a cancelling `cancel-in-progress` value and two dispatch-capable jobs sharing a job concurrency group on `self-check.yml`, extended P62 to require the active-run skip, and updated README, knowledge docs, OPERATIONS, WORKFLOW-INVENTORY, the guard-break report and `docs/RUNBOOK.md`. No other workflow was changed and no check was weakened.

Did not work: relying on `cancel-in-progress: false` alone; treating green scheduled runs as proof that the dispatch path was healthy (all 7 dispatch runs were cancelled or failed while scheduled runs succeeded); removing job-level concurrency or giving each job a separate group (both jobs and the heartbeat write `main` and must serialize); setting `cancel-in-progress: true`; filtering healer run history to completed runs; or relying on a manual dispatch to test the self-check path without checking the whole run conclusion.

Guard: P64

Prevention (K-83): keep the `keepalive` job gated to `github.event.schedule == '7 4 1 * *'` (or its repository cron) only, never `workflow_dispatch`; a manual or healer dispatch must run only `check`. Keep `cancel-in-progress: false` on the top-level and both job-level concurrency blocks, and never let two jobs that can run on the same event share the job concurrency group `status-writers-main`. Run `python3 scripts/check_workflow_shape.py <repo-root> --repo-name KingVacua/<repo>` and `python3 scripts/check_all.py <repo-root> --repo-name KingVacua/<repo> --skip-p25 --skip-p26` after changing `self-check.yml` or its template, and keep `python3 .github/self-check/check_template.py` and P22/P57 sync in place. In the healer, read recent runs without `status=completed` and skip a workflow whose newest run is `queued`, `in_progress` or another active status before the gap check; keep P62 and P64 enabled, keep the six safety tests, never dispatch while a run is active, and after any healer change run `--own-repo --dry-run` and check a real dispatch run reaches `success`.

## 2026-12-21 - full gate jobs ran past their 10-minute timeout and a nested end-to-end test reran the full suite (K-86) - VacuaInterval-GraphicNovel, pre-push-audit

Seen: 2026-12-21, on `KingVacua/VacuaInterval-GraphicNovel` `main` and pull request runs during work on PR #79 and PR #80.

Status: closed.

Symptom: the `status` job stopped as `cancelled` with step `Write docs/STATUS.md` still running at about 10 minutes, and the `pre-push audit` job could be killed at its 10-minute job timeout while `Run audit gates` was still running. A green change could look red, and a real failure could be hidden behind the killed job.

Cause (K-86): the full gate job timeout was 10 minutes, but the full gate can run longer: `scripts/check_all.py` allows 900 seconds (15 minutes) for one rule, and the end-to-end first-issue test ran `scripts/check_all.py` nested without skipping the test step, so the inner run repeated the full test suite inside the gate.

Evidence: GraphicNovel `status` run `50833909355` (push on `main` at `a1c53a9b45`, 2026-12-21T15:26:44Z) attempt 1 job `status` was `cancelled` at 15:37:06 after 10m15s, and attempt 2 was `cancelled` at 15:48:12 after 10m15s while `Write docs/STATUS.md` ran. Run `50803471700` attempt 1 was `cancelled` at 12:55:06 after 10m16s, while attempt 2 succeeded at 13:06:12 after 9m57s. Commit `6ba5c875db` raised `timeout-minutes` from 10 to 20 in `.github/workflows/pre-push-audit.yml` and `.github/workflows/status.yml`; commit `4727dfe043` added `CHECK_ALL_SKIP_TESTS=1` to `scripts/check_all.py`; commit `6d7a5f6012` set the marker in `tests/test_first_issue_end_to_end.py`; PR #80 merged at `9b02fce37c1565b93ddab10d455dd458b77b7d2f`. The audit `docs/audits/check-runner-hardening.md` records `Prevention rule: CI-GATE-TIMEOUT-AND-NESTED-E2E`.

Fixed by: GraphicNovel PR #80 gave both full-gate jobs 20 minutes and made the nested end-to-end test pass `CHECK_ALL_SKIP_TESTS=1` so `scripts/check_all.py` skips only the inner `tests` step; the check list stays at 15 checks and a normal run still prints `OK: all 15 checks passed`. `KingVacua/pre-push-audit` added rule P66 (`CI-GATE-TIMEOUT-AND-NESTED-E2E`) in `scripts/check_gate_timeout.py`, wired it into `scripts/check_all.py` and `scripts/knowledge_check.py`, added tests in `tests/test_gate_timeout.py`, and added the break-test row in `reports/guard-breaks-2026-12-17.md`. P66 fails a full-gate job with `timeout-minutes` below 20 or not strictly greater than the gate rule timeout, and fails an end-to-end test that runs `scripts/check_all.py` nested without `CHECK_ALL_SKIP_TESTS=1`; repositories without `scripts/check_all.py` are skipped.

Did not work: raising only the job timeout without stopping the nested full suite rerun leaves slow recursive tests in the gate; a job timeout shorter than the gate rule timeout lets GitHub kill the job before the gate reports a failure; checking only workflow YAML would miss the nested call inside the end-to-end test.

Guard: P66

Prevention (K-86): a CI job that runs the full gate must give itself at least 20 minutes and strictly more than the gate's own rule timeout, and an end-to-end test that runs `scripts/check_all.py` nested must set `CHECK_ALL_SKIP_TESTS=1` so the inner test step is skipped. Run `python3 scripts/check_gate_timeout.py <repo-root> --repo-name KingVacua/<repo>` or `python3 scripts/check_gate_timeout.py <repo-root> --repo-name KingVacua/<repo> --clones clones` after changing a gate workflow or an end-to-end test.


## 2026-12-22 - launch-gated scheduled workflows ran or failed red before launch values were set (K-87) - vacua-site

Seen: 2026-12-22, in `KingVacua/vacua-site` before PR #115.

Status: closed.

Symptom: scheduled workflows that need launch values could fail red or reach network work before those values were set, and a missing value was not named in one plain skip line. The run noise hid real breaks.

Cause (K-87): a scheduled workflow that needs a launch value had no shared front skip gate that names every missing value in one skip line and the step summary, exits 0 with no network call, and guards every later step on its ready output.

Evidence: `KingVacua/vacua-site` PR #115 (squash `3bed92b`) added `scripts/launch_gate.py` with the catalog of seven launch-gated workflows (`audit poll`, `domain cutover`, `launch readiness`, `live watch`, `retention`, `store backup`, `store integrity`), `scripts/launch_gate_check.py` with five refusals, and `tests/test_launch_gate.py` with one clean check and one break test per refusal. `docs/audits/launch-gated-workflows.md` lists each workflow and its exact values.

Fixed by: added the shared `scripts/launch_gate.py` front gate, wired it as the first step after checkout in all seven gated workflows, guarded every later step and dependent job on `steps.launch_gate.outputs.ready == 'true'`, added `scripts/launch_gate_check.py` and its break tests, and documented the catalog in `docs/audits/launch-gated-workflows.md`.

Did not work: no gate, one gate per workflow, a gate after network work, a skip when every value is set, a skip that returns a pass to a dependent step, a missing value not named in the skip line or step summary, or a gated workflow with no skip step.

Guard: P108 - `scripts/check_launch_gate.py` reads a target repository checkout by path and checks its shared launch gate helper, catalog and scheduled workflows; it fails a missing value not named in the one `SKIP` line or step summary, network work before the gate, a skip while every value is set, an unguarded dependent step, a gated workflow with no skip step, a malformed catalog and an unreadable or malformed checked file, skips a repository with no shared launch gate, and passes on the real `KingVacua/vacua-site` checkout without editing it; findings name the file, line and K-87 (`scripts/check_launch_gate.py`; `tests/test_launch_gate_guard.py`; wired into `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml`).

Prevention (K-87): a scheduled workflow that needs a launch value must start with one shared skip gate that prints one `SKIP <workflow>: needs <names>.` line, names every missing value in the step summary, exits 0 with no network call, and guards every later step on its ready output; a missing value not named, network work before the gate, a skip while every value is set, an unguarded dependent step, or a gated workflow with no skip step must fail. Run `python3 scripts/launch_gate_check.py` and its five break tests in `tests/test_launch_gate.py` after changing any gated workflow.

## 2026-12-22 - digest job inherited top-level contents: read and lost issues read (K-88) - automations

Seen: 2026-12-21, on `KingVacua/automations` `main` before PR #44.

Status: closed.

Symptom: the daily digest run failed and wrote the repository as an error row. The failure message named a missing `GH_TOKEN` warning, which was not the cause, so the real permissions break was hard to see.

Cause (K-88): `.github/workflows/scheduled-job.yml` had top-level `permissions: contents: read`. The `digest` job had no `permissions:` block of its own, so it inherited that list and every scope not listed became `none`. `jobs/github.mjs` `readRepo()` calls `GET /repos/{repo}/issues`; the request returned 403, the repository became an error row, and `runDigest()` exited 1. The same workflow's `check` job read issues fine because its own block granted `issues: write`.

Evidence: pre-fix `KingVacua/automations` `.github/workflows/scheduled-job.yml` top-level `permissions: contents: read`, `digest` job with no `permissions:` block, `jobs/github.mjs` `readRepo()` GET `/repos/{repo}/issues` returning 403, and `runDigest()` exiting 1. Fixed in `KingVacua/automations` PR #44, squash `3808e6d`: `digest` has its own `permissions:` block with `contents: read` and `issues: read`; `check` keeps `issues: write`. Fixtures `tests/fixtures/job_permissions/automations-eb8fc017` (fails, names `digest`) and `tests/fixtures/job_permissions/automations-3808e6d` (passes). `tests/test_job_permissions.py` has a break test for each refusal and the real-code pair. The sweep of the other 17 repositories is in `docs/audits/job-permissions.md`.

Fixed by: added `scripts/check_job_permissions.py` for P73, wired it into `scripts/check_all.py` and `scripts/knowledge_check.py`, added the two small fixtures and break tests, removed unused `issues: read` grants and added explicit job blocks in this repository's own workflows, staged `--skip-p73` for the other 17 repositories in `.github/workflows/check-workflows.yml` until their fixes land (the same staged pattern as P25), and listed what the sweep found in `docs/audits/job-permissions.md` without editing any other repository.

Did not work: assuming a top-level list grants every scope; checking only that a token exists; reporting every workflow with no `permissions:` anywhere and no API step; reporting a missing scope for a step that only reads files, runs tests or builds; editing other repositories' workflows or weakening P57 to fix the shared `self-check-template.yml`.

Guard: P73 - `scripts/check_job_permissions.py` runs in `scripts/check_all.py` for `pre-push-audit` and every fixed repository; `KingVacua/vacua-site` is staged with `--skip-p73` until its findings are fixed. It reads every workflow and the local steps and scripts each job runs, compares what the job needs with the token from the top-level and job blocks (unlisted = `none`), and prints one plain line per fault: reads issues with no `issues` grant, needs a write scope it lacks, no job `permissions:` block under a top-level list, `write-all`, or an excess grant. Findings name the file, line, job and K-88.

Prevention (K-88): give every job an explicit `permissions:` block that grants only the scopes its steps and the scripts they call use; never rely on inheriting a top-level list, and never use `write-all`. If a job reads issues, it needs `issues: read`; if it writes issues, comments on pull requests, writes a release or uploads a package, it needs that write scope in its own block. Run `python3 scripts/check_job_permissions.py <repo-root> --repo-name KingVacua/<repo>` and the break tests in `tests/test_job_permissions.py` after changing any workflow, API step or permissions block, and run `python3 scripts/check_all.py . --repo-name KingVacua/pre-push-audit` before pushing.

## 2026-12-22 - an inherited top-level token hid a missing job scope (K-89) - automations

Seen: 2026-12-22, in the P73 sweep of the other 17 repositories and the P74 fixes.

Status: closed.

Symptom: the P73 sweep found 77 jobs with no `permissions:` block while their workflow set a top-level list. The jobs still ran because the inherited list covered the scope they used today, so the missing scope was hidden. `KingVacua/automations` `.github/workflows/complexity.yml` job `measure` was the concrete example: it inherited top-level `contents: read`, its reads worked, and the `issues: write` scope it needs was absent and invisible.

Cause (K-89): an inherited token hides a missing scope. When a workflow sets top-level `permissions:` and a job has no `permissions:` block of its own, the job inherits that list and every scope not listed becomes `none`. If the top-level list covers what the job uses today, the job is green and the missing scope is not visible; a later edit that adds or changes an API step takes the scope away with no change to the job block. The `measure` job in `KingVacua/automations` `.github/workflows/complexity.yml` is the named example: its step `node jobs/complexity.mjs` writes issues at `jobs/complexity.mjs:395`, `405` and `412` and reads pull requests and actions through `jobs/github.mjs:315-317`, but the inherited token only granted `contents: read` until P74 added the job block.

Evidence: P73 sweep findings for the 16 repositories fixed in P74: 72 findings, of which 77 jobs had no job-level `permissions:` block (including `.github/workflows/complexity.yml:27` job `measure` in `KingVacua/automations`, which also lacked `issues: write`). P74 added explicit job blocks to 16 repositories and synced the `self-check-template.yml` job block to Orca, VacuaInterval and automations. The remaining 7 findings are in `KingVacua/vacua-site`, which is left for the site owner chat. P73 reports 0 findings on the fixed repositories after P74.

Fixed by: added explicit job-level `permissions:` blocks with only the scopes each job's steps use to the 16 fixed repositories: `automations` first (including `measure` with `actions: read`, `contents: read`, `issues: write`, `pull-requests: read`), then the other 15 repositories. Added the `render` job block to the canonical `.github/workflows/self-check-template.yml` and synced it to Orca, VacuaInterval and automations. Changed `.github/workflows/check-workflows.yml` so P73 enforces for `pre-push-audit` and every fixed repository, keeping `--skip-p73` only for `KingVacua/vacua-site`.

Did not work: relying on the top-level `permissions:` list because it covers the job today; adding a scope after the job fails; checking only whether a token exists; guessing scopes instead of tracing the steps; using `write-all`; editing `KingVacua/vacua-site` in this turn.

Guard: P73 - `scripts/check_job_permissions.py` runs in `scripts/check_all.py` and enforces an explicit job `permissions:` block whenever the workflow sets a top-level list; it compares the block with the scopes each job's steps and local scripts use and names the file, line, job and K-88.

Prevention (K-89): an inherited token hides a missing scope, because the top-level list covers it today and a later edit takes it away. Give every job in a workflow that sets top-level `permissions:` its own explicit `permissions:` block with only the scopes its steps and the local scripts they call use; the `measure` job in `KingVacua/automations` `.github/workflows/complexity.yml` is the named example. Run `python3 scripts/check_job_permissions.py <repo-root> --repo-name KingVacua/<repo>` and the break tests in `tests/test_job_permissions.py` after changing any workflow, API step or permissions block, and remove `--skip-p73` for a repository only after its findings are cleared.

## 2026-12-22 - ref-only concurrency group let a duplicate run cancel a merge check (K-90) - VacuaInterval-GraphicNovel, 16 repos

Seen: 2026-12-21 at merge commit `a1c53a9b45` in `KingVacua/VacuaInterval-GraphicNovel`, then across the fleet in the P75 sweep on 2026-12-22.

Status: closed.

Symptom: the merge commit `a1c53a9b` had `pre-push audit` and `status` cancelled together while `ci` and `book backup` passed, so the merge looked red when it was not. A duplicate push event on the merge commit cancelled the older attempt, and the cancelled check was not a failing step.

Cause (K-90): `concurrency.group` was keyed only on `github.ref` (shared by every commit on a branch) with `cancel-in-progress: true`, for example `group: pre-push-audit-${{ github.ref }}` in `.github/workflows/pre-push-audit.yml`; `status.yml` had the same shape in the incident and now sets `cancel-in-progress: false`. GitHub groups runs by the rendered key, so a new run on the same ref shares the group with an older run. With no commit id in the key, a run for a new commit can cancel an older commit's run, and a duplicate push can cancel the older attempt for the same merge commit, leaving checks `cancelled` instead of `success`.

Evidence: the P74 fleet sweep on fresh clones found 35 ref-only `cancel-in-progress: true` blocks in 17 repositories (0 in `KingVacua/VacuaInterval-RiftWardens`), including `pre-push-audit.yml` copies in 11 repositories and `VacuaInterval-GraphicNovel` `.github/workflows/pre-push-audit.yml:16`; the full list and risk classification are in `docs/audits/run-cancellation.md`. `KingVacua/vacua-site` has 2 findings left (`pre-push-audit.yml:16`, `signup-e2e.yml:15`) because P75 does not edit that repository; the other 33 findings in 16 repositories were fixed to `group: ${{ github.workflow }}-${{ github.ref }}-${{ github.sha }}`, keeping `cancel-in-progress: true`. `scripts/check_run_cancellation.py` reports 0 findings on those 16 repositories after the fixes and 2 on `KingVacua/vacua-site`.

Fixed by: added rule P74 in `scripts/check_run_cancellation.py`, wired it into `scripts/check_all.py`, `scripts/knowledge_check.py` and `.github/workflows/check-workflows.yml` with `--skip-p74` only for `KingVacua/vacua-site`, and added break tests in `tests/test_run_cancellation.py` (ref-only key with cancel true fails; sha key passes; cancel false passes; job-level and CLI cases). Changed the group key to `${{ github.workflow }}-${{ github.ref }}-${{ github.sha }}` in 33 `concurrency` blocks across 16 repositories, keeping the reusable workflows' unique prefixes (`book-vacua-registry-baseline-` and `validator-properties-`) before `${{ github.workflow }}` so a called run shares no group with its caller, including the canonical `self-check-template.yml` and its copies in Orca, VacuaInterval and automations, through one pull request per repository; the per-repo PR and merge commits are recorded in `docs/audits/run-cancellation.md`. Kept `cancel-in-progress: true` in every fixed block, including the two harmless single-purpose push checks noted in the audit. No timeout was raised and no check was weakened.

Did not work: leaving a ref-only key with `cancel-in-progress: true` and rerunning by hand; fixing only `VacuaInterval-GraphicNovel`; changing `cancel-in-progress` to `false` where a duplicate same-commit run can safely replace the older attempt; adding an allow-list for harmless blocks instead of fixing the key; editing `KingVacua/vacua-site` in P75.

Guard: P74 - `scripts/check_run_cancellation.py` runs in `scripts/check_all.py` for `pre-push-audit` and the 16 fixed repositories; `KingVacua/vacua-site` is staged with `--skip-p74` until its 2 findings are fixed by the site owner chat. It reads every workflow, reports every workflow-level or job-level `concurrency` block whose `cancel-in-progress` is true and whose ref-keyed `group` has no commit id, and names the repo, file, line, job or workflow, the `group:` line and K-90.

Prevention (K-90): when a `concurrency` block sets `cancel-in-progress: true`, include the commit id in the group key, for example `group: ${{ github.workflow }}-${{ github.ref }}-${{ github.sha }}`, so a new commit never cancels a run for an older commit and only a duplicate attempt for the same commit can replace the older attempt. Keep `cancel-in-progress: true` with the commit-id key where duplicate same-commit runs are safe, and never use a ref-only key with `cancel-in-progress: true` on a job a merge or the healer waits on or on a run that writes a report or backup. In a reusable workflow (`workflow_call`), keep its own unique prefix before `${{ github.workflow }}` because a called run sees the caller's workflow name; otherwise the caller and the called run can share a concurrency group and GitHub cancels both as a deadlock. Run `python3 scripts/check_run_cancellation.py <repo-root> --repo-name KingVacua/<repo>` and the break tests in `tests/test_run_cancellation.py` after changing any workflow concurrency block, and remove `--skip-p74` for a repository only after its findings are cleared.

## 2026-12-23 - fixed vacua-site kept its temporary P73 and P74 skips (K-91) - KingVacua/vacua-site

Seen: 2026-12-23, after `KingVacua/vacua-site` PR #120 fixed its last 7 P73 findings and its 2 P74 findings.

Symptom: the workflow checker still passed `--skip-p73` and then `--skip-p74` for `KingVacua/vacua-site` after the repository passed both rules, so a new fault there would be hidden in silence.

Status: closed.

Cause (K-91): P73 and P74 were staged for `KingVacua/vacua-site` with `--skip-p73 --skip-p74` in `.github/workflows/check-workflows.yml` while their findings were open. PR #120 (merge `0f58180d`) fixed all 9 findings and the site tests, signup e2e and pre-push audit went green on `main`, but the temporary skips stayed in the workflow. A skipped repository is never checked, so a skip that outlives its reason cannot report a new fault. P76 removed `--skip-p73`; P77 removed the last `--skip-p74`.

Evidence: `.github/workflows/check-workflows.yml` line 194 passed `--skip-p73 --skip-p74` for `KingVacua/vacua-site`; `python3 scripts/check_job_permissions.py` and `python3 scripts/check_run_cancellation.py` on a fresh clone of `KingVacua/vacua-site` at `main` `0f58180d5bf51690c929315e181fa96fe4519763` report 0 findings each. The break test in `tests/test_check_all.py::NightlyStepTest.test_nightly_workflow_has_no_rule_skip_for_a_repository` fails if any `--skip-p<n>` or `--skip P<n>` other than P25 and P26 appears in the workflow.

Fixed by: P76 removed `--skip-p73` for `KingVacua/vacua-site` from `.github/workflows/check-workflows.yml`; P77 removed the last `--skip-p74` and the vacua-site branch, so P73 and P74 run for every repository like the others. Extended the break test to cover both P73 and P74 and any other rule skip for a repository, updated `README.md`, `docs/OPERATIONS.md`, `docs/SERVICE-RUNBOOK.md`, `docs/audits/job-permissions.md` and `docs/audits/run-cancellation.md`, and regenerated `docs/RUNBOOK.md`. No check was weakened and no timeout was raised.

Did not work: leaving the temporary skips in place after the repository passed; waiting for a red run to notice, because the skipped rules never run.

Guard: P73 - `scripts/check_job_permissions.py` checks every repository, including `KingVacua/vacua-site`, and the break test `tests/test_check_all.py::NightlyStepTest.test_nightly_workflow_has_no_rule_skip_for_a_repository` fails if any skip for a real repository comes back into `.github/workflows/check-workflows.yml`.

Prevention (K-91): a temporary skip must be removed as soon as the repository passes its checker with zero findings, because a skip that outlives the reason hides any new fault in silence. Remove the skip in the same change that records the passing count, and never weaken the checker or re-add the skip. The same rule covers every temporary skip, not one rule at a time: the break test in `tests/test_check_all.py` reads `.github/workflows/check-workflows.yml` and fails if any `--skip-p<n>` or `--skip P<n>` other than P25 and P26 appears, so no per-repository skip can come back.

## 2026-12-23 - scheduled concurrency group without a ref shared one queue across refs (K-92) - pre-push-audit, VacuaInterval, vacua-site, VacuaInterval-GraphicNovel, automations

Seen: 2026-12-23, on fresh clones of all 18 contract repositories during the P78 sweep.

Symptom: scheduled workflows that also allow `workflow_dispatch` or `push` used a fixed `concurrency` group with no ref, so a branch dispatch or push shared one queue with the scheduled run on `main`. A run could wait behind another ref than the one it was for, and a new pending run could replace an older pending scheduled run.

Status: closed.

Cause (K-92): `concurrency.group` was a fixed name with no ref such as `workflow-checker`, `schedule-health` or `live-breaks`. GitHub keys concurrency on the group string across all refs. `cancel-in-progress: false` does not prevent one run from waiting behind another in the same group, and GitHub keeps only the newest pending run. P13 required a `concurrency:` block but did not require a ref key; P74 checked only ref-keyed groups with `cancel-in-progress: true`; no rule required a ref in a scheduled workflow's group.

Evidence: P78 sweep: 50 scheduled workflows in 9 repositories had a workflow-level group with no ref key. 20 are governed by P29 (`status-writers-main`) or P64 (`.github/workflows/self-check.yml`); 30 were P78 findings in 5 repositories. 12 in `pre-push-audit` were fixed in this PR; 18 remain in `VacuaInterval` (7), `vacua-site` (7), `VacuaInterval-GraphicNovel` (2) and `automations` (2), listed with file, line and owner chat in `docs/audits/scheduled-concurrency.md`. `python3 scripts/check_scheduled_concurrency.py . --repo-name KingVacua/pre-push-audit` reports 0 findings after the fixes.

Fixed by: added `scripts/check_scheduled_concurrency.py` for P78, wired it into `scripts/check_all.py` and `scripts/knowledge_check.py`, added `tests/test_scheduled_concurrency.py`, updated `README.md`, `.github/workflows/check-workflows.yml`, `reports/guard-breaks-2026-12-17.md` and `docs/audits/scheduled-concurrency.md`, added `${{ github.ref }}` to the concurrency group in 12 `pre-push-audit` workflows, and left the 18 findings in other repositories unchanged.

Did not work: relying on P13 (it only required a concurrency block) or P74 (it only checked ref-keyed groups with `cancel-in-progress: true`); making `cancel-in-progress: false` a substitute, because runs in one group still wait and a newer pending run replaces an older pending run; changing P29's `status-writers-main` group or the P22/P64 self-check template.

Guard: P78 - `scripts/check_scheduled_concurrency.py` runs in `scripts/check_all.py` for every checkout; it reports every workflow with a `schedule:` trigger whose workflow-level `concurrency` group has no ref key, except `status-writers-main` (P29) and `.github/workflows/self-check.yml` (P64/P22), and names the repo, file, line, `group:` line and K-92.

Prevention (K-92): every scheduled workflow that can run on another ref must key its concurrency group on a ref such as `${{ github.ref }}` (for example `group: <name>-${{ github.ref }}`), so a branch dispatch or push never shares a queue with the scheduled main run. Leave P29's `status-writers-main` and P64's self-check group as they are, and never use a bare fixed group for a scheduled workflow.

Decision: the P78 series is closed, 18 of 18 repos clean at vacua-site main `b182860`.

## 2026-12-23 - workflow-level permissions had no declared baseline or unused write scope (K-93) - pre-push-audit

Seen: 2026-12-23

Symptom: a workflow could leave out its top-level `permissions:` block and inherit the repository default token permissions for every job, and a write scope outside the six scopes P73 models was never checked for use.

Status: closed.

Cause (K-93): rule P37 failed only a workflow-level write scope that was written in the file, so a workflow with no top-level `permissions:` block passed. Rule P73 compared a job's needs with its token only for the six scopes it modeled (actions, checks, contents, issues, packages, pull-requests) and let a workflow with no `permissions:` anywhere and no API step pass. No rule required every workflow to declare a top-level `permissions:` block, so a file could leave token permissions to the repository default. A write scope such as `statuses`, `pages` or `deployments` was not checked as an unused grant at all.

Evidence: a fresh sweep of all 18 contract repositories with the P79 checker on 2026-12-23 reported 0 findings: all 122 workflow files declared a top-level `permissions:` block with no write scope, and P37 and P73 also reported 0 findings on every repository. Before P79, `python3 scripts/check_workflow_permissions.py <root>` reported nothing for a workflow with no top-level `permissions:` block (a P37 passing form), and no checker failed a `statuses: write`, `pages: write` or `deployments: write` grant with no step using it.

Fixed by: added rule P79 to `scripts/check_workflow_permissions.py`, wired it into `scripts/check_all.py` and `scripts/knowledge_check.py`, added `tests/test_workflow_permissions_p79.py`, updated `README.md`, `.github/workflows/check-workflows.yml` comments, `reports/guard-breaks-2026-12-17.md` and `docs/RUNBOOK.md`. No workflow was changed, and the sweep left 0 findings open.

Did not work: relying on P37 (it passes a workflow with no top-level block) or on P73 (it passes a workflow with no `permissions:` anywhere and no API step, and models only six scopes); a per-workflow allowlist inside a workflow file, because an exemption in the file it guards can be widened without the script.

Guard: P79 - `scripts/check_workflow_permissions.py --rule P79` runs in `scripts/check_all.py` for every checkout; it reports every workflow with no top-level `permissions:` block, every `permissions: write-all`, and every top-level or job-level write scope that is outside the script's allowlist (`actions`, `checks`, `contents`, `deployments`, `issues`, `pages`, `pull-requests`, `statuses`) or that no step uses, and names the repo, file, line and K-93.

Prevention (K-93): every workflow declares a top-level `permissions:` block (`permissions: {}` or the read-only scopes it needs), never uses `permissions: write-all`, and grants a write scope only when the scope is in the script's explicit allowlist and a step uses that write. Add a new scope to the allowlist in `scripts/check_workflow_permissions.py` together with step evidence and a test, never as an exemption in a workflow.

Hardening (K-93): `tests/test_workflow_permissions_hardening.py` covers malformed YAML, non-UTF-8 and CRLF files, scalar and empty `permissions:` blocks, a top-level write scope overridden to read at `jobs.<id>.permissions` (the finding says the job level wins), scopes outside the allowlist and allowlisted scopes with no step use, anchors and aliases, a scope inside a step, a very large file, a symlink, a path that leaves the repo, a missing workflows folder and a non-YAML file, so every case ends in one finding line or a clean pass and never a traceback.

## 2026-12-23 - a workflow read a secret or variable the repo did not have (K-94) - pre-push-audit, VacuaInterval, automations, vacua-prompt-library, vacua-site

Seen: 2026-12-23, in the P81 sweep of all 18 contract repositories.

Symptom: a scheduled or push workflow reads `secrets.NAME` or `vars.NAME` that the repository does not have. A missing name expands to an empty string, so the step fails in its own command far from the workflow line that named it, or the job quietly does less than it should. The run goes red and the reason is not obvious from the workflow file.

Status: closed.

Cause (K-94): no checker compared the names a workflow uses with the names the repository has. The repository name lists come from the GitHub API (`GET /repos/{owner}/{repo}/actions/secrets` and `.../actions/variables`) with a token in `GH_TOKEN`; without that comparison a workflow can name a new secret or variable before it exists, or keep a name that was removed, and nobody notices until a run fails.

Evidence: a fresh sweep of all 18 contract repositories on 2026-12-23 with `scripts/check_missing_secrets.py` reported 28 findings in 5 repositories: `KingVacua/pre-push-audit` 2 (`secrets.GH_TOKEN` in `check-workflows.yml` and `pr-preflight.yml`), `KingVacua/VacuaInterval` 1 (`secrets.NOTION_TOKEN` in `state-drift.yml`), `KingVacua/automations` 3 (`secrets.GH_TOKEN` in `complexity.yml` and `scheduled-job.yml`), `KingVacua/vacua-prompt-library` 3 (`secrets.PROPEL_API_KEY`, `PROPEL_MODEL`, `PROPEL_BASE_URL` in `live-run.yml`), and `KingVacua/vacua-site` 19 (`vars.VACUA_BASE_URL`, `secrets.VACUA_OWNER_TOKEN`, `secrets.VACUA_EMAIL_SENDER`, `secrets.DATABASE_URL`, `secrets.RESEND_API_KEY`, `secrets.VACUA_INTAKE_URL`, `secrets.VACUA_INTAKE_TOKEN` in its launch-gated workflows). All 18 repositories list zero repository secrets; only `KingVacua/VacuaInterval` has the variable `HYGIENE_SETUP_ENABLED` and `KingVacua/ApollyonCore` has `RENDER_TIMELINE_SERVICE_ID` and `TIMELINE_DEPLOY_ENABLED`. Each of the 28 steps handles the missing value in its own script (`launch_gate.py` prints `SKIP`, sets `ready=false` and exits 0; `state-drift.yml` prints a notice; the GH_TOKEN readers fall back to `GITHUB_TOKEN` or treat the token as optional), except `vacua-prompt-library` `live-run.yml`, which is a `workflow_dispatch`-only gated run that prints the missing secret names and exits 1. No repository was changed because no scheduled or push workflow fails on a missing name. The sweep was made with the live name lists from the GitHub API through the connected GitHub account; the command-line run with no `GH_TOKEN` prints `P81: skipped, no GH_TOKEN` and exits 0, as designed.

Fixed by: added `scripts/check_missing_secrets.py` for P81, added `tests/test_missing_secrets.py` (20 tests), wired the checker into `.github/workflows/check-workflows.yml` as its own last step, added rule P81 to `README.md`, added 81 to `EXTERNAL_SCRIPT_RULES` in `scripts/knowledge_check.py`, added the P81 row to `reports/guard-breaks-2026-12-17.md`, and regenerated `docs/RUNBOOK.md`.

Did not work: waiting for a red run to find a missing name; reading names from the workflow files instead of the GitHub API, because that cannot tell a name the repo has from one it does not; checking only `secrets.` and missing `vars.`; treating `GITHUB_TOKEN` as a repository secret; listing environment-scoped names with the repository endpoint, which cannot see them; editing other repositories for findings that are handled in their scripts.

Guard: P81 - `scripts/check_missing_secrets.py` runs as its own last step in `.github/workflows/check-workflows.yml` for every cloned repository; it reports every unprotected use of a missing repository secret or variable as `<repo>/.github/workflows/<file>.yml:<line>: P81 <secrets|vars> NAME is used but the repo does not have it`, exempts `GITHUB_TOKEN` and jobs with `environment:`, caches the name lists per repository for one run, and skips cleanly on a missing `GH_TOKEN` or a 403/404 API answer.

Prevention (K-94): before adding a workflow step that reads `secrets.NAME` or `vars.NAME`, add the repository secret or variable in GitHub settings, or guard the step with `if:` or `continue-on-error: true` when the value is optional; use `GITHUB_TOKEN` for the built-in token and environment-scoped names only in a job that declares `environment:`. Run `GH_TOKEN=<token> python3 scripts/check_missing_secrets.py <repo-root> --repo-name KingVacua/<repo>` and the break tests in `tests/test_missing_secrets.py` after changing a workflow that reads a secret or variable.

Hardening (K-94): `tests/test_missing_secrets.py` now has 38 tests; the added adversarial cases cover a secret in a step `with:` input, workflow-level and job-level `env:` (before and after `steps:`), step-level and job-level `if:` guards (including a reusable workflow call job with no steps), `continue-on-error: true`, present and missing `vars.NAME` names, the same missing name on three lines, `GITHUB_TOKEN` in dot, lowercase and bracket forms, `secrets: inherit`, YAML anchors and multi-line block scalars, a missing or whitespace `GH_TOKEN`, a 403 from `urlopen` and from the variables call, two repositories in a clones sweep (clean and two findings, grouped and sorted), and malformed YAML. One real fault was fixed: a secret used in a job-level `if:` of a reusable workflow call job was reported as a finding because the job has no steps; job-level `if:` lines are now guards for jobs without steps too.

## 2026-12-23 - a job with no timeout ran on the 360-minute default (K-95) - pre-push-audit

Seen: 2026-12-23, in the P83 sweep of all 18 contract repositories.

Symptom: a job with no `timeout-minutes` runs on GitHub's 360-minute default, so one hung step can use the daily quota and hide the real break. A value above 60 breaks the same cap even when the key is present.

Status: closed.

Cause (K-95): no checker required every job that runs steps to cap itself at 60 minutes or less. A workflow job could leave out `timeout-minutes` and inherit the 360-minute default, or set a value of 90 minutes, and no rule compared the value with the 60-minute cap. P66 checked only the minimum timeout on a full-gate job, not a missing timeout or a value above 60 on every job.

Evidence: a fresh read-only sweep of all 18 contract repositories on 2026-12-23 with `scripts/check_workflow_timeouts.py` read 122 workflow files with 158 jobs: 151 jobs run steps and 7 are reusable-workflow call jobs; 0 jobs are guarded with `if: false`. It reported 1 finding: `KingVacua/pre-push-audit/.github/workflows/red-runs.yml:36: P83 job "audit" has no timeout-minutes (or is above 60)` (the job set `timeout-minutes: 90`). The other 17 repositories had 0 findings; every other step-running job set a value from 1 to 60. After the fix, `python3 scripts/check_workflow_timeouts.py . --repo-name KingVacua/pre-push-audit` reports 0 findings.

Fixed by: added `scripts/check_workflow_timeouts.py` for P83, added `tests/test_workflow_timeouts.py` (18 tests), wired P83 into `scripts/check_all.py` and `scripts/knowledge_check.py`, added the `Check workflow timeouts` step to `.github/workflows/check-workflows.yml` next to P79 and P81, added the P83 row to `README.md` and `reports/guard-breaks-2026-12-17.md`, lowered the `red-runs.yml` `audit` job timeout from 90 to 60, and regenerated `docs/RUNBOOK.md`. No other repository was changed.

Did not work: relying on GitHub's 360-minute default; checking only that `timeout-minutes` exists without judging its value; treating a quoted string, an expression, 0 or a negative value as a valid cap; editing any other repository's workflows in this piece.

Guard: P83 - `scripts/check_workflow_timeouts.py` runs in `scripts/check_all.py` for every checkout and as its own step in `.github/workflows/check-workflows.yml` next to P79 and P81; it reports every job that runs steps with no `timeout-minutes` or a value other than a plain integer from 1 to 60, skips reusable-workflow call jobs (`uses:` with no steps) and jobs guarded with `if: false`, leaves malformed YAML to P43, and prints `<repo>/.github/workflows/<file>.yml:<line>: P83 job "<job id>" has no timeout-minutes (or is above 60)` at the job id line.

Prevention (K-95): give every job that runs steps a plain integer `timeout-minutes` from 1 to 60; 60 passes and a missing value, 0, a negative, a decimal, a quoted or non-numeric string, an expression or a value above 60 fails. A reusable-workflow call job (`uses:` with no steps of its own) and a job guarded with `if: false` need no timeout. Never rely on the 360-minute default. Run `python3 scripts/check_workflow_timeouts.py <repo-root> --repo-name KingVacua/<repo>` and the tests in `tests/test_workflow_timeouts.py` after changing any workflow job.

## 2026-12-23 - GitHub throttled frequent crons in a low-activity repo (K-96) - vacua-site, all eight self-check repos

Seen: 2026-12-23.

Symptom: `schedule health` run 51421585305 on main `b1aa70f3` failed at 19:42Z with `audit-poll.yml` and `live-watch.yml` in `KingVacua/vacua-site` reported STALE, even though both workflow files are valid.

Status: closed.

Cause (K-96): GitHub throttles frequent `schedule:` crons in a low-activity repository. Both 15-minute crons in `KingVacua/vacua-site` (`audit-poll.yml` with `8,23,38,53 * * * *` and `live-watch.yml` with `*/15 * * * *`) ran about once every 6 hours instead of every 15 minutes, while the daily and 6-hourly workflows in the same repository fired on time. `vacua-site` was the one repository with frequent crons and no `.github/workflows/heal-schedules.yml`; the seven repositories that carry the shared healer reported OK. P61 was right: the workflows were stale.

Evidence: `KingVacua/pre-push-audit` run 51421585305 (workflow `schedule health`, event `schedule`, head `b1aa70f3`) at 19:41Z printed `KingVacua/vacua-site .github/workflows/audit-poll.yml cron='8,23,38,53 * * * *' expected_gap=15m last_run=2026-12-23T15:10:03Z last_success=2026-12-23T15:10:03Z state=STALE reason='last run is 4h 31m old, older than 2 expected gaps plus 2h grace (2h 30m)'` and `KingVacua/vacua-site .github/workflows/live-watch.yml cron='*/15 * * * *' expected_gap=15m last_run=2026-12-23T16:35:57Z last_success=2026-12-23T16:35:57Z state=STALE reason='last run is 3h 5m old, older than 2 expected gaps plus 2h grace (2h 30m)'`. The five newest runs of each workflow before the fix were about 6 hours apart and each finished `success`. Both files are valid YAML with valid crons and the P78 concurrency group.

Fixed by: added `.github/workflows/heal-schedules.yml` (cron `1,31 * * * *`) and the byte-identical `.github/self-check/heal_missed_schedules.py` copy to `KingVacua/vacua-site`; added `KingVacua/vacua-site` to the `heal-script` and `heal-workflow` rows of `config/shared-files.json`; removed the two stale `KingVacua/vacua-site` entries from `contract/schedule-health-allow.json`; added tests in `tests/test_schedule_health.py` that lock the grace constants and fail if the shipped allow-list exempts any workflow; updated `tests/test_shared_drift.py`; and added this entry. No cron was slowed and no grace window was raised. Then hardened the shared healer so it skips a workflow with any `queued`, `in_progress`, `waiting`, `pending` or `requested` run, skips a last run whose conclusion is `skipped` or whose job annotation says the runner quota or billing blocked it, leaves a new workflow with no run history on `main` alone with a stated plain line, reports a dispatch HTTP 403 or 422 in one plain line and exits 0, and keeps one in-place `Missed schedule healing` issue that updates its body and adds one comment only when the facts change; synced the canonical `scripts/heal_missed_schedules.py` copy to all eight carrier repositories, added self-break tests in `tests/test_heal_own_schedules.py`, `tests/test_heal_missed_schedules.py` and `KingVacua/vacua-site` `tests/test_heal_missed_schedules.py`, added `HealWorkflowRulesTest` so `heal-schedules.yml` passes P78, P83, P79 and P81 like every other workflow, and added the healer section to `docs/RUNBOOK.md`.

Did not work: raising the P61 grace window; exempting `audit-poll.yml` or `live-watch.yml` in `contract/schedule-health-allow.json`; slowing a cron down to hide the gap; changing the valid workflow files or the P78 concurrency group; dispatching a workflow that already has a queued or running run; counting a run skipped by the runner quota or billing as a missed schedule; dispatching a new workflow with no run history; letting a dispatch HTTP 403 or 422 crash the job or open a second issue; updating the summary issue or adding a comment when the facts did not change.

Guard: P61 - `scripts/schedule_health.py` runs in `.github/workflows/schedule-health.yml` across all 18 contract repositories, keeps `STALE` at 2 expected gaps plus 1 hour grace (2 hours for gaps of 1 hour or under), and fails any visible `STALE`, `FAILING`, `NEVER RAN`, `UNKNOWN` or allow-list error. `tests/test_schedule_health.py` pins the grace constants and the empty shipped allow-list, so a wider grace or a workflow exemption fails the test suite. P62 (`scripts/heal_missed_schedules.py`), P63 (`scripts/check_heal_workflow.py`) and the tests in `tests/test_heal_own_schedules.py` lock the healer rules: active-run skip, skipped/quota/billing skip, no-history rule, one-line dispatch error, and one in-place issue updated only when facts change.

Prevention (K-96): a repository with frequent `schedule:` crons must carry the shared `.github/workflows/heal-schedules.yml` healer, because GitHub throttles frequent crons in a low-activity repository; the healer dispatches each workflow that is older than its expected cron gap and keeps the P61 scan green honestly. Never raise the P61 grace, never exempt a workflow in `contract/schedule-health-allow.json`, and never slow a cron to hide a throttle. Never dispatch a workflow that already has a queued or running run; skip a last run skipped or blocked by the runner quota or billing with one plain line; leave a new workflow with no run history on `main` alone; print a dispatch HTTP 403 or 422 as one plain line and exit 0 without opening a second issue; keep one in-place `Missed schedule healing` issue and add one comment only when the facts change. Keep `heal-schedules.yml` under P78/P83/P79/P81 like every other workflow (P29's `status-writers-main` group is the documented P78 exception for scheduled main writers). Run `python3 scripts/schedule_health.py --repo KingVacua/<repo>`, `python3 scripts/heal_missed_schedules.py --own-repo --repo KingVacua/<repo> --dry-run`, and the tests in `tests/test_schedule_health.py` and `tests/test_heal_own_schedules.py` after changing a schedule, the allow-list, the healer workflow or the healer script.

## 2026-12-24 - branch protection on main refused the self-check status commit (K-97) - all seven self-check repos

Seen: 2026-12-24.

Symptom: `self-check` run 51530227431 on `KingVacua/vacua-bridge` main `98d4272` failed at 06:51Z in job `Self-check and heal`, step `Commit the status file when it changed`, with `remote: error: GH006: Protected branch update failed for refs/heads/main.` and `2 of 2 required status checks are expected` on both push attempts. The self-check step before it had already printed `Failed: 0, late: 1, heals this run: 0`.

Status: closed.

Cause (K-97): branch protection was enabled on `main` in all 18 `KingVacua` repositories on 2026-12-24 with required status checks (`audit` and `forge` in `vacua-bridge`) and `enforce_admins=false` (docs/audits/secrets-and-permissions.md section 6). The self-check workflow commits `status/health.json` and pushes it with the repository's built-in `GITHUB_TOKEN`, which acts as `github-actions[bot]`, not as the admin owner. A new commit pushed by that token has no check runs yet, and pushes made with `GITHUB_TOKEN` do not start new workflow runs, so the required checks can never be present on the new commit. Branch protection therefore rejects the push with GH006. The keepalive job of the same workflow has the same commit and push steps.

Evidence: run 51530227431 job 159254548729 log: `heal: heal missed schedules is 196 minutes old; dispatched.`; self-check summary `Failed: 0, late: 1, heals this run: 0`; push log `remote: error: GH006: Protected branch update failed for refs/heads/main.` and `remote: - 2 of 2 required status checks are expected.`; `Push rejected; re-syncing with origin/main and retrying once.`; the same GH006 on the second push; `::error title=Status not written::The self-check status could not be pushed to main after one retry.`; `Process completed with exit code 1.` The branch API returned `protected: true`, required checks `audit` and `forge`, `enforcement_level: non_admins`. The newest status commit on `main` is `98d4272` at 03:34:19Z, before protection was applied.

Fixed by: updated the canonical `scripts/self_check.py` template and the rendered `.github/workflows/self-check.yml` so the status and keepalive commit steps keep the shared `status-writers-main` group and the second push try, and still print `::error` and exit 1 on any other refusal, but a `Protected branch update failed` refusal now prints `::warning title=Status not written::` (or `Keepalive not written`) and leaves the run green; synced the canonical script and rendered workflow to all seven self-check repositories (Orca, Stocks-Financial, VacuaInterval, VacuaInterval-Canon, automations, pre-push-audit, vacua-bridge); updated `tests/test_self_check.py`; and added this entry. No branch protection, setting, secret, check or retry was weakened or removed, and no other workflow was changed.

Did not work: changing branch protection or adding a bypass; pushing a new commit to a protected `main` with the workflow token; retrying the push; opening a pull request from the workflow (pull requests made with `GITHUB_TOKEN` start no checks, so the required checks never appear); weakening the required checks or the self-check assertions; removing the status or keepalive commit steps.

Guard: P29 - `tests/test_workflow_writers.py` keeps the shared `status-writers-main` group and the second push try for every scheduled writer. P22 (`scripts/check_self_check_drift.py`) keeps every self-check repository's script and rendered workflow equal to the canonical template, so the protected-main handling reaches all carriers together. P45 (`scripts/check_workflow_git.py`) keeps the token out of argv and keeps the auth header set before and unset after the push.

Prevention (K-97): a workflow that pushes to a protected `main` with the built-in `GITHUB_TOKEN` will be refused with GH006 `required status checks are expected` because a bot push cannot carry its own required checks; treat a `Protected branch update failed` refusal as a warning that names the unwritten file and keep the run green, while any other push refusal still prints `::error` and exits 1. Never weaken branch protection or a required check, never add a bypass or a secret for this, and never use `|| true` on the push. When changing the self-check template, re-render `.github/workflows/self-check.yml`, sync the canonical `scripts/self_check.py` and the rendered workflow to all seven self-check repositories, and run `python3 scripts/check_self_check_drift.py`, `python3 scripts/check_shared_drift.py`, `python3 -m unittest tests.test_self_check tests.test_workflow_writers` and `python3 scripts/knowledge_check.py`.

## 2026-12-24 - status snapshots moved from protected main to the status branch (K-98) - all eight status writer repos

Seen: 2026-12-24.

Symptom: after K-97 kept the run green, `status/health.json`, `status/heal.json` and `status/health-report.json` on `main` stopped updating because every token push to protected `main` is refused with GH006 `required status checks are expected` (`pre-push-audit` uptime run 51535494418 failed at 07:24Z the same way). Humans and `scripts/uptime.py` would read stale snapshots from `main`.

Status: closed.

Cause (K-98): branch protection on `main` requires checks a `GITHUB_TOKEN` push cannot carry, so a snapshot committed to `main` cannot be refreshed without a bypass or secret, and both were ruled out. The snapshots need an unprotected branch a bot can write.

Evidence: `KingVacua/vacua-bridge` self-check run 51536446829 and run 51530227431 print `remote: error: GH006: Protected branch update failed for refs/heads/main.` with `2 of 2 required status checks are expected` on both push tries. `KingVacua/pre-push-audit` uptime run 51535494418 job 159271654488 prints the same GH006 on both tries in step `Commit the report when it changed`.

Fixed by: moved the status snapshot commits to the unprotected `status` branch in every status writer: `.github/workflows/self-check.yml` (seven self-check repos, rendered from canonical `scripts/self_check.py`), `.github/workflows/heal-schedules.yml` (eight heal-schedules callers), and `pre-push-audit`'s `.github/workflows/heartbeat.yml` (uptime). Each writer loads the current snapshot from `status` first, creates the branch once from the current commit when it is absent, keeps the same file names and content, keeps `status-writers-main` and the second push try, and never force-pushes. A protected-branch refusal still prints one warning and leaves the run green; any other refusal still prints `::error` and exits 1. `scripts/uptime.py` reads `status/health.json` from the `status` branch raw URL. Each repo README and `status/README.md` names the `status` branch and its raw links. Added tests in `tests/test_self_check.py`, `tests/test_workflow_writers.py` and `tests/test_uptime.py`, and this entry.

Did not work: changing branch protection, adding an admin or bot bypass, adding a secret, committing snapshots to `main`, force-pushing the `status` branch, or using `|| true` on a push.

Guard: P29 - `tests/test_workflow_writers.py` keeps the shared `status-writers-main` group and the second push try for every scheduled writer to `main` or the `status` branch. P22 (`scripts/check_self_check_drift.py`) keeps every self-check repository's script and rendered workflow equal to the canonical template; P63 (`scripts/check_heal_workflow.py`) and shared drift keep `heal-schedules.yml` equal to the canonical copy. P45 (`scripts/check_workflow_git.py`) keeps the token out of argv and keeps the auth header set before and unset after the push. `tests/test_self_check.py` locks loading from the `status` branch, create-once without force push, and the warning-only protected case.

Prevention (K-98): keep branch protection on `main` unchanged and write bot snapshots to the unprotected `status` branch, never to `main`. Each writer must load the latest snapshot from `status` before it edits, create the branch once when it is missing, preserve its file names and content, retry once without force push, and keep a protected-branch refusal as a warning that leaves the run green while every other refusal stays a hard error. Read status files from the `status` branch raw URL and point humans there from the README and `status/README.md`. Run `python3 scripts/check_self_check_drift.py`, `python3 scripts/check_shared_drift.py`, `python3 -m unittest tests.test_self_check tests.test_workflow_writers tests.test_uptime tests.test_heal_own_schedules` and `python3 scripts/knowledge_check.py` after changing a status writer or `scripts/uptime.py`.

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

## 2026-12-24 - security alert guard stayed only in the canonical repository (K-100) - all 17 other repos

Seen: 2026-12-24.

Symptom: after the K-99 cleanup, open code scanning and Dependabot alerts were 0 in the estate, but 17 of the 18 contract repositories had no weekly alert guard. A new open alert in any of those repositories could sit open with no red run and no notice unless a person watched it by hand.

Status: closed.

Cause (K-100): the guard added for K-99 lived only in `KingVacua/pre-push-audit`. One repository's built-in `GITHUB_TOKEN` cannot read another repository's alert list, so a single central guard cannot see the other 17 repositories. Each repository must run its own copy with its own token; without that copy, 17 repositories had no scheduled check of their open alert counts.

Evidence: on 2026-12-24 `.github/workflows/alert-guard.yml` and `scripts/alert_guard.py` existed only in `KingVacua/pre-push-audit`; the other 17 contract repositories had no alert-guard workflow and no alert guard script. `config/shared-files.json` did not list alert guard carriers, so a missing or drifted copy was not caught.

Fixed by: copied `.github/workflows/alert-guard.yml` and `scripts/alert_guard.py` to all 17 other contract repositories at the same paths with read-only `contents: read`, `security-events: read` and `vulnerability-alerts: read` permissions, the same API reads and alert-count failure, and one Monday minute per repository (`:02` to `:10` and `:12` to `:19` UTC; canonical `pre-push-audit` keeps `:29`). Added `alert-guard-script` (`exact`) and `alert-guard-workflow` (`schedule`) entries for all 18 contract repositories in `config/shared-files.json`. Extended `scripts/check_shared_drift.py` with the `schedule` comparison, which allows only the single cron minute to differ, rejects a canonical minute or another edit, and makes P65 fail when two carriers share a cron minute; added the carrier paths to the shared-scope detection. Added P87 to `README.md` and `EXTERNAL_SCRIPT_RULES`, updated `README.md`, `docs/OPERATIONS.md` and the generated `docs/RUNBOOK.md`, and added this entry.

Did not work: adding an app token or secret so one central workflow could read all repository alert lists; asking a person to watch each repository by hand; weakening or dismissing alerts; running the guard with write scopes or alert mutation permissions.

Guard: P87 - all 18 contract repositories carry `.github/workflows/alert-guard.yml` and byte-identical `scripts/alert_guard.py`; `scripts/check_shared_drift.py` P57/P65 checks missing, unlisted and drifted copies and fails duplicate schedule minutes; P84 and `tests/test_alert_guard.py` keep the guard read-only and fail on any open alert. `tests/test_shared_drift.py` and `tests/test_shared_drift_p65.py` prove the schedule comparison and duplicate-minute finding.

Prevention (K-100): keep both guard files in every contract repository at `.github/workflows/alert-guard.yml` and `scripts/alert_guard.py`; change only the single cron minute per repository so no two carriers share a minute, keep the canonical repository at `29 9 * * 1`, and never add a write scope, dismissal or alert edit. Add or change carriers only through a PR and update the shared table for all 18 repositories. Run `python3 scripts/check_shared_drift.py . --repo-name KingVacua/pre-push-audit --clones clones --table config/shared-files.json --canonical-dir . --contract contract/contract.json --p65` (expect `ok (18 repos, 132 copies, 0 drift)`), `python3 -m unittest tests.test_shared_drift tests.test_shared_drift_p65 tests.test_alert_guard`, `python3 scripts/knowledge_check.py`, `python3 scripts/operations_check.py` and `python3 scripts/runbook_check.py` after changing the guard, its carriers or the shared table.

## 2026-12-24 - scheduled heartbeat committed straight to protected main (K-101) - Orca

Seen: 2026-12-24.

Symptom: `Apollyon heartbeat` run 51597187449 on `KingVacua/Orca` main `5e1e615` failed at 13:43Z in job `pulse`, step `Commit refreshed snapshot`, after the snapshot was written and committed locally. The push was refused twice with `remote: error: GH006: Protected branch update failed for refs/heads/main.` and `5 of 5 required status checks are expected`.

Status: closed.

Cause (K-101): `main` in Orca is protected with five required status checks and `enforcement_level: non_admins`: `test (3.10)`, `test (3.11)`, `test (3.12)`, `Render the template and compare` and `audit`. The heartbeat workflow still committed `status/heartbeat.json` to `main` and pushed it with the built-in `GITHUB_TOKEN` (`github-actions[bot]`, a non-admin). A token push cannot satisfy required checks on its own new commit and does not start workflows, so every push is refused with GH006. The snapshot already had an unprotected home: the `status` branch exists for Orca status snapshots and is not protected (`protected: false`, no rulesets). K-98 moved the self-check, heal and uptime snapshots to `status` but left the heartbeat writer on `main`.

Evidence: run 51597187449 job 159476724627 log: `heartbeat written (pass)`, local commits `34b731a` and `43d749d`, then `remote: error: GH006: Protected branch update failed for refs/heads/main.` and `remote: - 5 of 5 required status checks are expected.` on both attempts, ending with `::error title=Snapshot not written::The heartbeat snapshot could not be pushed to main after one retry.` `.github/workflows/heartbeat.yml` had a bare `git push` (default `main`) and retried against `origin/main`; its job had `contents: write` and the token was present and the local commit succeeded, so this was not a permissions or missing-secret failure. The Orca main branch API returned `protected: true` with those five contexts and `enforcement_level: non_admins`; the `status` branch returned `protected: false`. The workflow runs under `status-writers-main` and its retry did not help because the rejection was branch protection, not a push race.

Fixed by: changed Orca `.github/workflows/heartbeat.yml` so `Commit refreshed snapshot` writes `status/heartbeat.json` to the unprotected `status` branch instead of `main`: it copies the new snapshot to `$RUNNER_TEMP`, loads the current `status` branch (creating it from the current commit once if absent), commits only `status/heartbeat.json`, pushes `HEAD:status` with a local auth header, re-syncs to `origin/status` and retries once on rejection, keeps any protected-branch refusal as one warning that leaves the run green, and still hard-fails other refusals with the auth header removed. Kept `status-writers-main`, job-level `contents: write`, the same file path and content, and both workflow triggers. Updated Orca `README.md` and `status/README.md` to link `status/heartbeat.json` on the `status` branch, and updated the PPA operations table row. Branch protection on Orca `main` was not changed: all five required checks stay required. Added `tests/test_heartbeat_workflow.py` (2 tests) which reads the workflow and fails if any `git push` line does not target `HEAD:status` or if `HEAD:main`/`origin/main` appears; this test fails on the old workflow and passes on the fix.

Did not work: changing branch protection, removing a required check, adding a bypass or secret, using a token to push to protected `main`, or retrying the direct `main` push; the old workflow already retried once and got GH006 both times.

Guard: P29 - `tests/test_workflow_writers.py` and `scripts/check_workflow_git.py` keep the shared `status-writers-main` group, the second push try and token-in-config handling; Orca `tests/test_heartbeat_workflow.py` keeps the heartbeat snapshot writer on the `status` branch and forbids a `main` push target.

Prevention (K-101): a scheduled writer must never commit straight to a protected `main`; write snapshots to the unprotected `status` branch (or a pull request or run artifact) and point readers there. Keep branch protection and every required check as strong as it is, never add a bypass or secret, keep `status-writers-main` and the one retry, and make a protected-branch refusal a warning only while other push failures stay red. Check every scheduled workflow for `git push` to `main` or a bare `git push`; the audit on 2026-12-24 found the same pattern still in `pre-push-audit` (`customers-watch.yml`, `ecosystem-report.yml`, `flake-ledger.yml`), which this pass did not change. Add a workflow-shape test like Orca `tests/test_heartbeat_workflow.py` so a return to a direct `main` push fails in CI. Run `python3 scripts/knowledge_check.py`, `python3 scripts/runbook_check.py` and the Orca `python -m unittest discover -s tests` after changing a writer.

## 2026-12-24 - Repository Organizer report live pilot failed on the GitHub commit lookup (K-102) - pre-push-audit

Seen: 2026-12-24.

Symptom: the first real `organizer-report.yml` workflow_dispatch run (run 51662368187 on branch `feat/p94-pilot-organizer-report-2026-12-24`) exited 2 with no organizer error line in the log, and the second run (51663339789) printed `Repository Organizer: commit list for branch add-p25-workflow-state in KingVacua/pre-push-audit returned dict, not a list.` then `##[error]Process completed with exit code 2.` No report pull request was opened and the `organizer-report-2026-12-24` branch did not exist on the remote.

Status: closed.

Cause (K-102): `scripts/organizer_hosts.py` read branch commits with `GET /repos/{owner}/{repo}/commits/{branch}`. That endpoint returns one commit object (a dict), not a list, so the host adapter raised `returned dict, not a list`; branch names containing `/` (such as `add-p25-workflow-state`'s branch or `feat/...` names) also need URL encoding in a path segment, and a raw slash in that location 404s. The report workflow ran the organizer inside `output=$(python3 scripts/repo_organizer.py --dry-run --save)` under `set -e`, so when the command exited 2 its captured stdout/stderr was discarded by the shell before the step failed, leaving no error line in the job log. Local unit tests used a fake fetch keyed to the old path, so they never exercised the real list endpoint response shape or an encoded slash branch.

Evidence: run 51663339789 job log line `Repository Organizer: commit list for branch add-p25-workflow-state in KingVacua/pre-push-audit returned dict, not a list.` followed by exit code 2; run 51662368187 had only the step exit 2 and no organizer line; `git ls-remote` showed no `organizer-report-2026-12-24` head after both runs; the organizer host had `commit list` on `/commits/{branch}` and the workflow had the bare command substitution. After changing the host to `GET /repos/{owner}/{repo}/commits?sha=<url-encoded-branch>&per_page=1` with `urllib.parse.quote(name, safe="")`, and changing the workflow to capture the output with `if ! output=$(...); then printf '%s\n' "$output"; exit 2; fi`, live run 51663892920 completed green at 20:48:04Z, opened PR #250 (`Repository Organizer daily report for 2026-12-24`) with report files `reports/organizer/2026-12-24.md` and `reports/organizer/2026-12-24.json`, printed summary line `Organizer report: 1 repositories read, 17 switched off, 8 findings in total.`, and the merge script merged PR #250 as `c31be17740fec101fc02f8ef189696a89f30ee34` at 20:48:00Z with every check green.

Fixed by: changed `scripts/organizer_hosts.py` to call the list commits query endpoint with the branch name URL-encoded in the `sha` query parameter, added `tests/test_repo_organizer.py::OnReportTest.test_branch_names_with_slashes_are_url_encoded` (the fake fetch raises on any unexpected URL, so it fails on the old path) and updated the shipped-settings test to require only the pilot repository on; changed `.github/workflows/organizer-report.yml` to keep the organizer command inside an `if !` capture and print the captured output before exiting 2, and added `tests/test_repo_organizer_report.py::WorkflowRulesTest.test_workflow_prints_the_report_error_when_the_report_command_fails`. The live run above proved the full path and PR #250 was merged on green; the docs line `KingVacua/pre-push-audit is the pilot repository and it is on.` is in `docs/REPOSITORY-ORGANIZER.md`.

Did not work: retrying the workflow on the old host code; reading branch commits from `/commits/{branch}` and expecting a list; letting shell command substitution swallow organizer output under `set -e`; turning off the report check, merging by hand, or weakening a required check.

Guard: P107 - `scripts/check_organizer_commit_guard.py` checks `scripts/organizer_hosts.py`, `.github/workflows/organizer-report.yml` and `tests/test_repo_organizer.py` in `KingVacua/pre-push-audit`: it fails a `/commits/{branch}` endpoint, a raw unencoded branch name, a bare `$(...)` capture or a dropped error print path, and a fake-transport test missing a branch name with `/`, `#` and `+` or `unexpected URL`; `tests/test_repo_organizer.py::OnReportTest.test_branch_names_with_slashes_are_url_encoded` requires the encoded `/commits?sha=fix%2Fold%231%2B2&per_page=1` URL and rejects any other URL, and `tests/test_repo_organizer_report.py::WorkflowRulesTest.test_workflow_prints_the_report_error_when_the_report_command_fails` requires the captured output print before exiting 2.

Prevention (K-102): for any GitHub host lookup, read branch commits from `GET /repos/{owner}/{repo}/commits?sha=<branch>&per_page=1` and URL-encode the branch name with `urllib.parse.quote(name, safe="")`; never assume `/commits/{branch}` returns a list. In a workflow, never put a command whose error line must be seen inside a bare `$(...)` under `set -e`: capture it with `if ! output=$(...); then printf '%s\n' "$output"; exit 2; fi` and test that print path. Keep a fake-transport test that raises on unexpected URLs and includes a branch with `/`, `#` and `+` so wrong endpoints or raw path segments fail in CI, and run the real pilot workflow after any change. Before merging the report, the merge script must see every check green; never merge a red pull request and never weaken a check. Run `python3 -m unittest tests.test_repo_organizer tests.test_repo_organizer_report tests.test_repo_organizer_report_merge tests.test_guard_breaks`, `python3 scripts/knowledge_check.py`, `python3 scripts/check_all.py . --repo-name KingVacua/pre-push-audit --skip-p26`, `python3 scripts/operations_check.py` and `python3 scripts/runbook_check.py` after changing the organizer host, its workflow or this rule.

## 2026-12-25 - three scheduled report writers pushed straight to protected main (K-103) - pre-push-audit

Seen: 2026-12-25.

Symptom: `customers-watch.yml`, `ecosystem-report.yml` and `flake-ledger.yml` ran `git push --quiet origin HEAD:main` from a schedule. `main` is protected and requires `audit` and `Render the template and compare`, and a `GITHUB_TOKEN` push cannot satisfy required checks on its own new commit, so the first report that changed would be refused with GH006. The push also bypassed the pull request rule every other change follows.

Status: closed.

Cause (K-103): the three writers were written before `main` gained protection, on the model of the old status writers. K-98 moved the self-check, heal and heartbeat snapshots to the `status` branch, and K-101 moved the Orca heartbeat, but these three scheduled report workflows still committed straight to `main`. No test failed because `tests/test_workflow_writers.py` (P29) only checks that a scheduled writer to `main` or `status` uses the shared group and a second try; it did not fail on the write to `main` itself.

Evidence: `tests/test_workflow_writers.py` passed on the old workflows; the yaml read from the three files on 2026-12-25 showed `git push --quiet origin HEAD:main` and `contents: write` only; GitHub branch protection for `main` showed `enforce: non_admins` and the two required checks.

Fixed by: each writer now writes the same files to a dated report branch (`customers-watch-YYYY-MM-DD`, `ecosystem-report-YYYY-MM-DD`, `flake-ledger-YYYY-MM-DD`), reuses that branch when it already exists, opens one pull request with `gh pr create` and merges only when every check run passed through `scripts/organizer_report_merge.py --kind <kind>`. `organizer_report_merge.py` gained a `--kind` profile table with a strict branch pattern, title prefix and body marker per report kind; the default `organizer` kind is unchanged. Job permissions gained `actions: write`, `checks: read` and `pull-requests: write`; the jobs keep `group: status-writers-main` and `cancel-in-progress: false`. `docs/OPERATIONS.md`, `README.md` and `tests/test_workflow_writers.py` were updated.

Did not work: changing branch protection, adding a bypass or a secret, keeping the direct `HEAD:main` push and adding a second try, or opening a pull request without approving its own `action_required` runs (a `GITHUB_TOKEN` pull request does not start its checks until approved).

Guard: P29 - `tests/test_workflow_writers.py` fails when `customers-watch.yml`, `ecosystem-report.yml` or `flake-ledger.yml` contains `HEAD:main` or `HEAD:status`, and requires each to push to a dated report branch, open a pull request and call `scripts/organizer_report_merge.py --kind <kind>`; `tests/test_repo_organizer_report_merge.py` locks each profile to its own branch, title and marker.

Prevention (K-103): a scheduled writer must never push to `main` or the `status` branch; it writes a dated branch, opens one pull request with a body marker and merges only when every check run passed. Never weaken branch protection or a required check to make a bot push pass. Run `python3 -m unittest tests.test_workflow_writers tests.test_repo_organizer_report_merge`, `python3 scripts/check_workflows.py . --repo-name KingVacua/pre-push-audit`, `python3 scripts/operations_check.py`, `python3 scripts/knowledge_check.py` and `python3 scripts/runbook_check.py` after changing a report writer.

## 2026-12-25 - concurrency group keyed on the commit id cancelled nothing (K-104) - pre-push-audit

Seen: 2026-12-25.

Symptom: workflows with `group: ${{ github.workflow }}-${{ github.ref }}-${{ github.sha }}` and `cancel-in-progress: true` kept every stale run burning minutes after a new push, because each new commit made a new group. The P95 survey found the same shape in 24 workflows across 15 repositories.

Status: closed.

Cause (K-104): P74 (K-90) requires a commit id in a ref-keyed group when `cancel-in-progress` is true, so that a duplicate run for the same commit cannot cancel the attempt that matters. That guard stopped a same-commit cancel but left `cancel-in-progress: true` on a group no other commit can join, so nothing ever cancels. The old shape passed P13 and P74 and looked like cancellation was configured.

Evidence: `docs/repo-process-audit.md` lists the 24 workflows; `scripts/check_workflows.py` and `scripts/check_run_cancellation.py` accept both shapes; the workflow in `pre-push-audit.yml` on 2026-12-25 had the sha group with `cancel-in-progress: true`.

Fixed by: `pre-push-audit.yml` now uses `group: ${{ github.workflow }}-${{ github.ref }}` with `cancel-in-progress: ${{ github.event_name == 'pull_request' }}`: a new pull request push cancels the stale run on the same ref, and a push to `main` or a schedule never cancels a run. `tests/test_workflow_writers.py` locks this shape for this repository.

Did not work: changing only the group without changing `cancel-in-progress` (P13 and P74 fail or the main run is cancelled), or cancelling on every event (a push to `main` would lose its audit result).

Guard: P74 - `check_run_cancellation.py` still fails any `cancel-in-progress: true` on a ref-keyed group without a commit id, P13 still fails a writing job that cancels a run, and `tests/test_workflow_writers.py` fails when `pre-push-audit.yml` uses the sha group or cancels more than `pull_request`.

Prevention (K-104): cancel stale runs with `group: ${{ github.workflow }}-${{ github.ref }}` and `cancel-in-progress: ${{ github.event_name == 'pull_request' }}` on a read-only job; never put `github.sha` in the group together with `cancel-in-progress: true`, and never cancel a required check on `main`. Run `python3 scripts/check_workflows.py . --repo-name KingVacua/pre-push-audit`, `python3 scripts/check_run_cancellation.py .`, `python3 -m unittest tests.test_workflow_writers` and `python3 scripts/knowledge_check.py` after changing a concurrency block.

## 2026-12-25 - process rules lived in a survey report instead of a check (K-105) - pre-push-audit

Seen: 2026-12-25.

Symptom: after the P95 round, the four process rules (concurrency group on every non-deploy workflow, `timeout-minutes` on every job, `AGENTS.md` with the four process lines, no unknown push to a protected branch) existed only as a one-off survey in `docs/repo-process-audit.md`. Repositories skipped in that round (`VacuaInterval`, `VacuaInterval-RiftWardens`, `vacua-site`) still lacked `AGENTS.md` and `VacuaInterval` still had three book workflows with no concurrency group, while `VacuaInterval-Canon`, `VacuaInterval-GraphicNovel` and four manual `pre-push-audit` workflows still pushed straight to protected `main`; nothing failed for any of it.

Status: closed.

Cause (K-105): the P95 survey was a local one-time scan with no recurring check over the 18 organizer repositories. The per-repo checkers P13, P74 and P83 run inside `check_all.py` on cloned checkouts during the workflow checker, but no check required a root `AGENTS.md` with the four process lines and no check compared a workflow's `git push` target with the protected branch list from the API. A repository skipped by the round, or a writer left alone because it needs the owner's word, therefore stayed a silent report line instead of a watched red job.

Evidence: `docs/repo-process-audit.md` recorded the four rules and the skipped repositories; a local scan on `main` before this piece showed `VacuaInterval` with no `AGENTS.md` and `book-vacua-ci-lane.yml`, `book-vacua-review-watch.yml` and `book-vacua-security-audit.yml` with no concurrency group, `VacuaInterval-RiftWardens` and `vacua-site` with no `AGENTS.md`, `canon-index.yml` and `status.yml` pushing to protected `main`, and no red run for any of them. The first `process-guard` run on the pull request reported those findings in one line per repository and exited 1.

Fixed by: added `scripts/process_guard.py` (plain Python 3, GET requests only, token from `GH_TOKEN` or `GITHUB_TOKEN`), which reads every repository in `config/organizer.json` (all 18, including switched-off repositories) and checks the four rules from the default branch tree and blobs, printing one line per repository and `ok (18 repos)` when clean, exiting 1 on any finding and 2 when the check itself cannot run; added the `process-guard` job in `.github/workflows/check-workflows.yml` on the twice-daily schedule, manually and on pull requests to this repository only (watch-only and not required yet; the long `check` job skips on pull requests; the job passes the built-in `github.token` as `GITHUB_TOKEN`, because this repository has no `GH_TOKEN` secret and the first PR run failed with `No token in GH_TOKEN or GITHUB_TOKEN`); added `tests/test_process_guard.py` with a fake API that fails on unexpected URLs; added rule P88 to `README.md`, added 88 to `EXTERNAL_SCRIPT_RULES` in `scripts/knowledge_check.py`, added the P88 and `scripts/process_guard.py` rows to `reports/guard-breaks-2026-12-17.md`, updated `docs/OPERATIONS.md`, regenerated `docs/RUNBOOK.md` and wrote the `Round 1 verified` table and the priority order of the remaining direct-to-`main` writers in `docs/repo-process-audit.md`.

Did not work: relying on a one-off identity scan or on a report line; checking only the repositories that were cloned during the workflow checker; expecting the existing per-repo P13, P74 and P83 checks to catch a missing `AGENTS.md` or a push to a protected branch.

Guard: P88 - `scripts/process_guard.py` checks the four rules for all 18 organizer repositories with GET requests only, prints one line per repository and `ok (18 repos)` when clean, and exits nonzero on any finding; `.github/workflows/check-workflows.yml` runs it in the `process-guard` job on the schedule, manually and on pull requests to this repository; `tests/test_process_guard.py::ProcessGuardTest.test_missing_concurrency_fails`, `test_missing_timeout_fails`, `test_missing_agents_fails`, `test_push_to_protected_main_fails` and `test_clean_18_repos_prints_ok` prove each rule with a fake API, and `WorkflowShapeTest` locks the job shape.

Prevention (K-105): put a process rule in a named check on a schedule, not only in a survey report or a pull request description; read the list of repositories from `config/organizer.json` so a switched-off repository is still checked, compare every `git push` target with the API's `protected` flag, and print one line per repository plus `ok (N repos)` when clean so a skipped run and a clean run look different. Never weaken, skip or remove a check to make the guard green; fix the finding in the repository that owns it or record it for the owner without editing their workflow. Keep a fake-API test that raises on unexpected URLs and covers all four rules. Run `python3 -m unittest tests.test_process_guard tests.test_guard_breaks`, `python3 scripts/check_all.py . --repo-name KingVacua/pre-push-audit --skip-p26`, `python3 scripts/knowledge_check.py`, `python3 scripts/runbook_check.py`, `python3 scripts/operations_check.py` and `python3 scripts/check_doc_commands.py . --repo-name KingVacua/pre-push-audit` after changing the guard, its workflow job or this rule.

## 2026-12-25 - failed runs and PR failures had no triage or safe heal path (P97) (K-106) - all 18 repos

Seen: 2026-12-25.

Symptom: when a workflow job or pull request check failed, a person had to read the whole log and decide by hand whether to rerun, raise one timeout, install a tool or hand the failure to a fix chat. A missing secret was reported without naming the secret for the owner, and a live-site break on https://vacuainterval.com was found by a person instead of by a scheduled check.

Status: closed.

Cause (K-106): there was no fixed triage path from one evidence line to one cause entry and one plan. The cause entries explained failures after the fact and `red_runs.py` grouped red runs for a report, but no tool classified a failed run or PR into ten fixed classes, healed only the three safe classes, checked pull request failures before merge, or checked the live site on a schedule.

Evidence: three real failed runs on 2026-12-23 to 2026-12-25, written up in `docs/failure-triage.md`: KingVacua/Orca run 51581851042 gave `permission` (K-101, `remote: error: GH006: Protected branch update failed for refs/heads/main.`); KingVacua/pre-push-audit run 51729886100 gave `data-or-db` (K-81, a schedule `state=STALE` line for `ci-response-events.yml`); KingVacua/pre-push-audit run 51461655819 gave `flake-timing` (K-76, `state=STALE`, recorded in `plans/knowledge/flakes.json` with later green run 51463811631 on the same commit `da3d6b8`). The live check on 2026-12-25 found `https://vacuainterval.com/pricing` returns HTTP 404 while the root returns 200 with `$9.77` and `/fix-log` returns 200.

Fixed by: added `scripts/failure_triage.py` (plain Python 3, token from `GH_TOKEN` or `GITHUB_TOKEN`, redacts token values from logs and output), which classifies a saved log or an API run into `flake-timing`, `missing-tool`, `missing-secret`, `permission`, `timeout`, `dependency-drift`, `oversized-file`, `data-or-db`, `real-code` or `unknown`, prints one evidence line and its K entry plus a plan, and with `--heal` heals only `flake-timing` (one rerun of the failed jobs; never a second attempt and never when a later success is recorded), `timeout` (a PR raising only that job's `timeout-minutes`, capped at 60) and `missing-tool` (a PR adding the recorded install step before the failing step); every other class and the five frozen guard-flagged repos (VacuaInterval, VacuaInterval-Canon, VacuaInterval-GraphicNovel, VacuaInterval-RiftWardens/Unacceptable Online and vacua-site) get a fix brief only, and a missing secret names the exact secret for Jermont without its value. Added `--preflight` to classify failed runs on a PR's last commit and comment the verdict and plan once with marker `<!-- failure-triage-preflight -->`, and `--runtime` to check the live site root, `/pricing` for `$9.77` and `/fix-log` (falling back to `curl --resolve vacuainterval.com:443:216.24.57.16` when DNS is odd) and classify a broken response the same way. Added `pr-failure-preflight` and `runtime-check` jobs to `.github/workflows/check-workflows.yml` with the built-in `github.token` (no repository secret; preflight is watch-only and not a required check; runtime is schedule-only; both skip on push). Added `tests/test_failure_triage.py`, rule P97 to `README.md`, 93 to `EXTERNAL_SCRIPT_RULES` in `scripts/knowledge_check.py`, the P97 and `scripts/failure_triage.py` rows to `reports/guard-breaks-2026-12-17.md`, updated `docs/OPERATIONS.md`, wrote `docs/failure-triage.md` and regenerated `docs/RUNBOOK.md`.

Did not work: relying on a report-only tool or a person reading the log; guessing a class when no signature matches (the tool prints `unknown` with no K entry and asks for a new cause entry); editing `main` directly with a heal; raising every job timeout; rerunning a flake that already has a later success or has already been rerun once; printing or reading secret values.

Guard: P97 - `scripts/failure_triage.py` classifies one evidence line to one K entry and one plan, heals only the three safe classes with PRs or one rerun, refuses the five frozen repos, never prints secret values, comments once on a PR and checks the live site routes; `.github/workflows/check-workflows.yml` runs it in `pr-failure-preflight` on pull requests and `runtime-check` on the schedule only; `tests/test_failure_triage.py::ClassRuleTest`, `EditTest`, `HealTest`, `PreflightTest`, `RuntimeTest` and `WorkflowShapeTest` prove every class, edit, heal boundary, preflight-once and runtime case.

Prevention (K-106): when a run or pull request fails, read the log and run `python3 scripts/failure_triage.py --repo <owner/name> --run-id <id>` to get one evidence line, K entry and plan before acting. Heal only `flake-timing` (one rerun), `timeout` (one-job PR, never global) and `missing-tool` (PR adding the recorded install before the failing step); otherwise write the fix brief with the exact evidence line and run link, and for a missing secret tell Jermont the exact secret name without its value. Never edit `main` directly, never touch the five frozen guard-flagged repos, and never weaken a check to turn a run green. Run `python3 -m unittest tests.test_failure_triage tests.test_guard_breaks`, `python3 scripts/check_all.py . --repo-name KingVacua/pre-push-audit --skip-p26`, `python3 scripts/knowledge_check.py`, `python3 scripts/runbook_check.py`, `python3 scripts/operations_check.py` and `python3 scripts/check_doc_commands.py . --repo-name KingVacua/pre-push-audit` after changing the triage tool, its workflow jobs or this rule.

## 2026-12-25 - stale work had no weekly recycle path (P98) (K-107) - all 18 repos

Seen: 2026-12-25.

Symptom: merged and old branches, old open pull requests, docs whose commands or links no longer existed, old-format files and closed knowledge entries with only a manual guard sat unused instead of becoming salvage notes, triage lines or knowledge drafts; a person had to find and rewrite them by hand.

Status: closed.

Cause (K-107): there was no weekly sweep across the 18 organizer repositories that turned stale work into useful material without deleting anything. The P95 survey was a one-time report, and no rule kept the five frozen guard-flagged repositories read-only while a sweep reads them.

Evidence: the real-state run on 2026-12-25 read the 18 local checkouts and live open PR list: 483 remote branches older than 7 days, 16 open PRs, and wrote `docs/salvage/2026-12-25.md` with 89 items: 35 salvage notes, 12 triage lines, 26 knowledge entry drafts and 16 safe-to-delete mentions. The older baseline named 267 branches older than 7 days and 12 old open PRs; the first note records both the baseline and the fresh measured count. No branch, PR, file or issue was deleted.

Fixed by: added `scripts/stale_recycler.py`, `config/recycle.json`, `tests/test_stale_recycler.py`, `.github/workflows/stale-recycler.yml` (Monday 05:00 UTC schedule only, top-level `permissions: {}`, job scopes `contents: write`, `pull-requests: write` and `issues: write`, timeout 45 minutes), rule P98 in `README.md`, the P98 and `scripts/stale_recycler.py` rows in `reports/guard-breaks-2026-12-17.md`, the weekly row in `docs/OPERATIONS.md`, regenerated `docs/RUNBOOK.md`, and the first real note `docs/salvage/2026-12-25.md`.

Did not work: deleting stale branches, PRs, files or issues; editing or opening PRs in the five frozen repositories; stopping after a failed route instead of taking the next; repeating the older 267/12 baseline as if it were measured today.

Guard: P98 - `scripts/stale_recycler.py` reads `config/recycle.json`, turns every stale item into a salvage note, triage line, knowledge draft or safe-to-delete mention, never calls a DELETE endpoint, never edits the frozen five, catches each route failure and takes the next, and writes the real measured counts; `.github/workflows/stale-recycler.yml` runs it weekly on the schedule only; `tests/test_stale_recycler.py::PublishTest.test_frozen_repo_is_never_edited_or_opened`, `tests/test_stale_recycler.py::PublishTest.test_no_delete_endpoint_exists_in_the_script` and `tests/test_stale_recycler.py::PublishTest.test_combined_prepush_pr_contains_other_repo_items` fail when a frozen repo is edited, anything is deleted, or another repo's items are dropped from the single pre-push-audit note.

Prevention (K-107): recycle stale work weekly into useful material; never delete a branch, PR, file or issue; keep the five frozen guard-flagged repositories read-only except for plain comments allowed by the token; take the next route after a failed one; write the measured real counts and keep the older baseline as context only. Run `python3 -m unittest tests.test_stale_recycler tests.test_guard_breaks`, `python3 scripts/check_all.py . --repo-name KingVacua/pre-push-audit --skip-p26`, `python3 scripts/knowledge_check.py`, `python3 scripts/runbook_check.py`, `python3 scripts/operations_check.py` and `python3 scripts/check_doc_commands.py . --repo-name KingVacua/pre-push-audit` after changing the recycler, its config or its workflow.

## 2026-12-25 - requirements.txt had unpinned requirements (P99) (K-108) - all 18 repos

Seen: 2026-12-25.

Symptom: `KingVacua/Stocks-Financial` `requirements.txt` listed `alpaca-py` and `pytest` with no version. A new release could break the build with no change of ours, and the file broke prevention rule P3 (pip uses `==`).

Status: closed.

Cause (K-108): P3 checked only `pip install` lines inside workflow files; no check read `requirements.txt`, so an unpinned or ranged requirement passed every gate. The repository had no lock or freeze file and its CI installed only its own `pytest==9.2.0`, so the requirements install was not exercised.

Evidence: newest green run on main before the fix was CI run 51751906544 at `585773ed42e00f64c7b81d0061ec3628fc0739c8`; its test job log installed `pytest==9.2.0`, did not install `alpaca-py`, and no lock or freeze file exists. A throwaway virtual environment installed the current release and pip selected `alpaca-py==0.45.0`; the cp311 wheel for 0.45.0 also resolves for the CI Python 3.11. Fixed in `KingVacua/Stocks-Financial` PR #31.

Fixed by: pinned `requirements.txt` to `alpaca-py==0.45.0` and `pytest==9.2.0`; added `scripts/check_requirements.py` and `tests/test_check_requirements.py` proving failure on `alpaca-py` and `alpaca-py>=0.1`, plus `docs/audits/requirements-pinning.md` and the local check in `AGENTS.md`; added rule P99 to `README.md`, 99 to `EXTERNAL_SCRIPT_RULES` in `scripts/knowledge_check.py`, the P99 and `scripts/process_guard.py` rows in `reports/guard-breaks-2026-12-17.md`, and the P99 check in `scripts/process_guard.py` with tests for bare, ranged, exact and frozen-repo cases; regenerated `docs/RUNBOOK.md`.

Did not work: relying on workflow `pip install` checks alone; leaving a bare or ranged requirement in `requirements.txt`; touching the five frozen read-only repositories (bounded ranges in `KingVacua/vacua-site` wait for Jermont's word); editing CI workflows to hide the gap.

Guard: P99 - `scripts/process_guard.py` reads every non-frozen repository's root `requirements.txt` through the GitHub API, fails on a bare requirement (`alpaca-py`) or a ranged one (`alpaca-py>=0.1`, `~=`, `<`, `>`, `!=` or a wildcard), passes exact `==` pins, skips comments, blank lines and `-r` option lines, and leaves the five frozen repositories alone; `tests/test_process_guard.py::ProcessGuardTest.test_bare_requirement_fails_p99`, `tests/test_process_guard.py::ProcessGuardTest.test_ranged_requirement_fails_p99`, `tests/test_process_guard.py::ProcessGuardTest.test_exact_pins_pass_p99` and `tests/test_process_guard.py::ProcessGuardTest.test_frozen_repo_requirements_are_read_only_skipped_p99` prove it.

Prevention (K-108): pin every direct requirement in `requirements.txt` with `==`; never leave a bare or ranged requirement; add or change a pin only with evidence of the version (workflow log, lock file or a throwaway install). Run `python3 scripts/check_requirements.py` in `KingVacua/Stocks-Financial`, and `python3 -m unittest tests.test_process_guard tests.test_guard_breaks`, `python3 scripts/check_all.py . --repo-name KingVacua/pre-push-audit --skip-p26`, `python3 scripts/knowledge_check.py`, `python3 scripts/runbook_check.py` and `python3 scripts/operations_check.py` after changing this rule.

## 2026-12-25 - canon-index workflow pushed straight to protected main (K-109) - VacuaInterval-Canon

Seen: 2026-12-25

Symptom: `KingVacua/VacuaInterval-Canon` `.github/workflows/canon-index.yml` committed `docs/CANON-INDEX.md` and ran `git push origin HEAD:main` after a push to `main`. `main` is protected, so GitHub refuses a `GITHUB_TOKEN` push with GH006 and the index stops updating.

Status: closed.

Cause (K-109): `canon-index.yml` wrote the regenerated index straight to protected `main`, which process rule P88 forbids for an unknown writer. The workflow already had a no-change gate and a non-cancelling concurrency group, so it passed every older check and only the protected-branch rule failed it.

Evidence: process guard reported `KingVacua/VacuaInterval-Canon: pushes to protected branch main: .github/workflows/canon-index.yml` before P100; the workflow had `concurrency: group: canon-index-main` with `cancel-in-progress: false` and still targeted `HEAD:main`. The fix merged as `KingVacua/VacuaInterval-Canon` PR #45 (`c74d0e08b2b8bb255470c838ccb5aab2f220f163`); after it, process guard reported `KingVacua/VacuaInterval-Canon: ok`.

Fixed by: `canon-index.yml` now exits when the index is unchanged, commits the regenerated index to a run-scoped branch and opens a pull request with `gh pr create` using the built-in token. It keeps the non-cancelling concurrency group, adds `pull-requests: write` for the job and leaves the index audit logic alone. `AGENTS.md` states what the repository is and where the knowledge entries live.

Did not work: changing branch protection, adding a bypass or a secret, keeping the direct `HEAD:main` push, or weakening the process guard rule.

Guard: P88 - `scripts/process_guard.py` rule 4 fails any unknown workflow that pushes to a protected branch, and `tests/test_process_guard.py::ProcessGuardTest.test_push_to_protected_main_fails` proves it.

Prevention (K-109): never push directly to protected `main`; a scheduled or push-triggered writer commits to a branch and opens a pull request, and keeps `cancel-in-progress: false` when it writes. Never weaken the guard or add a bypass. Run `python3 scripts/process_guard.py --organizer config/organizer.json` and `python3 -m unittest tests.test_process_guard tests.test_guard_breaks` after changing a writer.

## 2026-12-25 - self-check could not dispatch a schedule-only workflow (K-110) - pre-push-audit

Seen: 2026-12-25

Symptom: the scheduled `self-check` run 51785472818 on `main` at `c82651e` failed in job `Self-check and heal` step `Re-run, enable or dispatch this repository's own workflows` with `RuntimeError: HTTP 422 on POST /repos/KingVacua/pre-push-audit/actions/workflows/stale-recycler.yml/dispatches`. The stale recycler job could never be healed, and every later self-check would fail on the same call.

Status: closed.

Cause (K-110): `self_check.py` dispatches every late scheduled workflow by file name. Its client treats only HTTP 404 on a write as a skip (`NotFound`), and `heal()` catches only `NotFound`, with a comment that says a workflow without `workflow_dispatch` cannot be dispatched. GitHub answers HTTP 422 `Unprocessable Entity` for `POST .../dispatches` on a workflow with no `workflow_dispatch` trigger, so the 422 became a hard error and exited 1. `.github/workflows/stale-recycler.yml` had `on: schedule:` only (Monday 05:00 UTC, P98). It had no run on `main` yet, so `assess()` marked it late and `heal()` tried to dispatch it. No guard required a scheduled workflow to declare `workflow_dispatch`.

Evidence: job 160094493556 log ended with `urllib.error.HTTPError: HTTP Error 422: Unprocessable Entity`, then `RuntimeError: HTTP 422 on POST /repos/KingVacua/pre-push-audit/actions/workflows/stale-recycler.yml/dispatches` and `Process completed with exit code 1.` The workflow file on main `c82651e` had `on:` with `schedule:` only and no `workflow_dispatch`. `.github/self-check/self_check.py` raises `RuntimeError` for HTTP 422 and catches only `NotFound` for a dispatch. All other 22 scheduled workflow files in `.github/workflows` already had `workflow_dispatch`; only `stale-recycler.yml` did not.

Fixed by: added `workflow_dispatch:` to `.github/workflows/stale-recycler.yml`; the Monday 05:00 UTC cron, `permissions: {}`, concurrency group, timeout and steps are unchanged, so the self-check can now dispatch it and a person can run it by hand. Added `tests/test_self_check.py::RepoWorkflowDispatchTest.test_every_scheduled_workflow_declares_workflow_dispatch`, which fails on the old workflow and passes on the fix. Added the schedule-trigger rule to `scripts/process_guard.py` and `tests/test_process_guard.py::ProcessGuardTest.test_schedule_without_workflow_dispatch_fails` and `test_schedule_with_workflow_dispatch_passes`. Updated the README and `docs/OPERATIONS.md` lines that said the recycler was schedule only, and regenerated `docs/RUNBOOK.md`.

Did not work: making `self_check.py` skip a workflow that has no `workflow_dispatch` (the late job would stay unhealed and the check would pass by skipping the work it was meant to do); treating HTTP 422 as a 404 skip; removing the recycler schedule or deleting the workflow; weakening the self-check.

Guard: P88 - `scripts/process_guard.py` fails any workflow with a `schedule:` trigger and no `workflow_dispatch` trigger; `tests/test_process_guard.py::ProcessGuardTest.test_schedule_without_workflow_dispatch_fails` and `test_schedule_with_workflow_dispatch_passes` prove both shapes; `tests/test_self_check.py::RepoWorkflowDispatchTest.test_every_scheduled_workflow_declares_workflow_dispatch` checks every workflow in this repository.

Prevention (K-110): every workflow that has a `schedule:` trigger must also declare `workflow_dispatch`, so the self-check can heal it and a person can run it by hand; never make the self-check pass by skipping a workflow it cannot dispatch, and keep the HTTP 422 an error. Treat GitHub dispatch validation errors as validation errors, not 404s. Run `python3 -m unittest tests.test_self_check tests.test_process_guard tests.test_guard_breaks`, `python3 scripts/check_all.py . --repo-name KingVacua/pre-push-audit --skip-p26`, `python3 scripts/knowledge_check.py`, `python3 scripts/runbook_check.py` and `python3 scripts/operations_check.py` after changing a scheduled workflow or the self-check.

## 2026-12-25 - process guard stayed red on post-merge main after the self-check fix (K-111) - pre-push-audit

Seen: 2026-12-25.

Symptom: after P102 merged as `3d4c3457`, `process_guard.py` on main still exited 1 and the `process-guard` job stayed red. The guard reported 6 findings in 3 of 18 repositories: `VacuaInterval` (no `AGENTS.md`; no concurrency group in `book-vacua-ci-lane.yml`, `book-vacua-review-watch.yml` and `book-vacua-security-audit.yml`), `VacuaInterval-GraphicNovel` (`.github/workflows/status.yml` pushes to protected `main`) and `vacua-site` (no `AGENTS.md`). `pre-push-audit` itself was `ok`.

Status: open.

Cause (K-111): P102 cleared the only `pre-push-audit` finding (the schedule-only stale recycler, K-110), but `process_guard.py` (P88) is watch-only and still checks all 18 organizer repositories. The remaining 6 findings are in the three repositories that P95 left for their owner chats and that need edits in their own repositories (`VacuaInterval` and `vacua-site` `AGENTS.md` and workflow concurrency; `VacuaInterval-GraphicNovel` protected-branch push in `status.yml`). The guard exits 1 while any finding is open, so main's guard cannot be green until those owner repositories are fixed; no pre-push-audit-only change can make it exit 0 without skipping repositories or weakening the check.

Evidence: workflow_dispatch run 51801188999 on main `3d4c345731c9bbf8b1a99ac2ca23395891a71688`, job `process-guard` 160144573947, printed `KingVacua/pre-push-audit: ok`, then the three repository lines, `process guard: 6 finding(s) in 3 of 18 repos.` and `Process completed with exit code 1.` The earlier PR #263 process-guard job 160111187251 had 7 findings in 4 repos including the pre-push-audit stale-recycler finding; that finding cleared after merge.

Fixed by: no change to `process_guard.py` or the owner workflows; the guard was not weakened and no repository was skipped. P102's schedule rule is clean for `pre-push-audit`. The remaining findings stay assigned to their owner repositories. P103 did not edit `VacuaInterval`, `VacuaInterval-GraphicNovel` or `vacua-site` because the brief says to leave other workflows alone and prior rounds left them for their owner chats.

Did not work: expecting P102 to clear all process-guard findings; treating the pre-push-audit `ok` line as a green 18-repo guard; adding a baseline, skip list or frozen-repo exemption to force exit 0 (that would weaken P88).

Guard: P88 - `scripts/process_guard.py` checks all 18 organizer repositories and exits 1 while any finding is open; `tests/test_process_guard.py` proves each rule and `WorkflowShapeTest` locks the job; the `process-guard` job runs on schedule, workflow_dispatch and pull requests in `.github/workflows/check-workflows.yml`.

Prevention (K-111): a watch-only guard job that is red on main is an open work item for the repository that owns each finding, not a pass. Fix each finding in its owner repository with a PR, or record the owner decision; never add a baseline, skip a repository or edit unrelated workflows to make the guard exit 0. Check the post-merge guard run on main, not only the pull request run.

## 2026-12-25 - a site fetch 503 was reported as site payload drift (K-112) - pre-push-audit

Seen: 2026-12-25.

Symptom: issue #262 was opened as `Site payload drift found (2026-12-25)` with `Changed key: none reported` after the live site payload check failed to fetch the public site file with `HTTP Error 503: Backend.max_conn reached`. The site had no drift; a later passing run closed the issue with a fixed comment.

Status: closed.

Cause (K-112): `scripts/check_site_payload.py` raised the generic `PayloadError` for a fetch failure and exited 2. `scripts/site_payload_drift_issue.py` treated every nonzero `--check-exit-code` as a drift failure and opened or updated the drift issue, so an infrastructure fetch error became false site drift. `scripts/check_site_payload_guard.py` (P71) required the fetch-error test only to fail closed; it did not require a separate infrastructure failure result or forbid an issue on exit 2.

Evidence: issue #262 body had `Check output: Site payload check failed: contract service-request cannot fetch https://raw.githubusercontent.com/KingVacua/vacua-site/main/app/intake.py: HTTP Error 503: Backend.max_conn reached.` and `Changed key: none reported`; the comment on 2026-12-25T12:31:32Z said the drift was fixed. `scripts/check_site_payload.py` had one `PayloadError` path for `fetch_url`; `scripts/site_payload_drift_issue.py` had `if exit_code == 0` pass and treated every other exit code as drift.

Fixed by: `scripts/check_site_payload.py` now raises `FetchError` from `fetch_url` and prints `Site payload infrastructure failure: ...` with exit code 2, never a stale-fixture or mismatch drift line. `scripts/site_payload_drift_issue.py` now treats only exit code 0 as pass and exit code 1 as drift; any other exit code prints one infrastructure failure line, makes no GitHub API call, opens, updates or closes no issue, and exits 1. Added `tests/test_site_payload.py::SitePayloadTest.test_live_fetch_error_reports_infrastructure_failure_not_drift` (a real `HTTPError 503: Backend.max_conn reached` through `fetch_url`) and updated `test_live_mode_fetch_error_fails_closed`; added `tests/test_site_payload_drift_issue.py::SitePayloadDriftIssueTest.test_fetch_error_is_infrastructure_failure_and_never_drift_issue` and `test_exit_two_without_marker_is_infrastructure_failure_not_drift`. Extended P71 (`scripts/check_site_payload_guard.py` and `tests/test_site_payload_guard.py`) to require the infrastructure failure path and the new break test. Updated README, `docs/OPERATIONS.md`, `docs/SERVICE-RUNBOOK.md` and regenerated `docs/RUNBOOK.md`.

Did not work: treating all nonzero check exit codes as drift; printing a stale-fixture or mismatch line on a fetch error; opening or closing the drift issue on an infrastructure failure.

Guard: P71 - `scripts/check_site_payload_guard.py` requires `scripts/check_site_payload.py` to keep the `Site payload infrastructure failure` path and `raise FetchError(`, and requires `tests/test_site_payload.py::SitePayloadTest.test_live_fetch_error_reports_infrastructure_failure_not_drift`; `tests/test_site_payload_guard.py::SitePayloadGuardP71Test.test_check_script_missing_infrastructure_failure_fails_p71` and `test_payload_tests_missing_fetch_infrastructure_test_fails_p71` prove the guard fails when either is removed.

Prevention (K-112): keep drift and infrastructure failure separate. Only exit code 1 from `scripts/check_site_payload.py --live` means site drift and may open or update the drift issue. A fetch or check error must print `Site payload infrastructure failure: ...`, exit 2 and never produce a drift line or change an issue; `scripts/site_payload_drift_issue.py` must exit nonzero and make no API call for any exit code other than 0 or 1. Run `python3 -m unittest tests.test_site_payload tests.test_site_payload_drift_issue tests.test_site_payload_guard`, `python3 scripts/check_site_payload_guard.py . --repo-name KingVacua/pre-push-audit`, `python3 scripts/check_all.py . --repo-name KingVacua/pre-push-audit --skip-p26`, `python3 scripts/knowledge_check.py` and `python3 scripts/runbook_check.py` after changing the payload check or drift issue script.

## 2026-12-25 - CI test job installed only pytest and not requirements.txt (K-113) - KingVacua/Stocks-Financial

Seen: 2026-12-25.

Symptom: the `KingVacua/Stocks-Financial` `.github/workflows/ci.yml` `test` job installed only `pytest==9.2.0` and never installed the packages in `requirements.txt`. The tests passed, but the pinned `alpaca-py==0.45.0` dependency was never installed or exercised in CI.

Status: closed.

Cause (K-113): `ci.yml` had an explicit `pip install pytest==9.2.0` step and went straight to `pytest -q`; no step read `requirements.txt`. The tests replace the `alpaca` module with a fake (`tests/test_hardening.py::_install_fake_alpaca`), so the suite passed without the real library. P99 pinned `requirements.txt`, but no workflow rule required a test job to install it, and P41 only required the test runner to be installed.

Evidence: newest green CI run on main before the fix was run 51778024132 at `6c8e0cb051ab4fc14ee60a1e8909c553052770d8` (PR #31 merge); the `test` job log ran `pip install pytest==9.2.0` then `pytest -q` and never installed `requirements.txt` or `alpaca-py`. Fixed in `KingVacua/Stocks-Financial` PR #32 (`f450bce2401a5ec1d7d5ea926fbaf107f2a21867`); its PR test job 160154863861 on Python 3.11.18 ran `python -m pip install -r requirements.txt`, collected `alpaca-py==0.45.0` and passed `pytest -q`. Newest main runs 51804610570 (CI) and 51804610556 (pre-push audit) succeeded.

Fixed by: added one step, `python -m pip install -r requirements.txt`, to the `test` job in `.github/workflows/ci.yml` before `pytest -q`, reusing the existing Python 3.11 setup and pinned actions. Added `docs/audits/requirements-install.md` (the repo has no `plans/knowledge/ci-causes.md`). No other workflow changed and no check was weakened or skipped. P106 (`scripts/check_test_requirements.py`) now automates the prevention rule for this repository's workflows.

Did not work: relying on `pip install pytest==9.2.0` alone; faking `alpaca` in tests and assuming the requirements were covered; replacing or weakening the test step; fixing unrelated workflow or process-guard findings.

Guard: P106 - `scripts/check_test_requirements.py` scans the workflows in `KingVacua/pre-push-audit` itself and fails a job that runs `pytest` when no earlier step in the same job installs `requirements.txt`; P99 still checks the pins and P41 still checks the test runner.

Prevention (K-113): a CI test job that runs `pytest` must install the repository's pinned `requirements.txt` in the same Python environment before the test command (`python -m pip install -r requirements.txt`), and reuse the existing Python setup and pinned actions. Keep `requirements.txt` exact with `==` and run `python3 scripts/check_requirements.py` when it changes. Run `python3 scripts/knowledge_check.py --write-report`, `python3 scripts/make_runbook.py`, `python3 scripts/knowledge_check.py` and `python3 scripts/runbook_check.py` after changing this note.

## 2026-12-25 - requirements install rule stayed manual because no guard scanned pre-push-audit workflows (K-114) - pre-push-audit

Seen: 2026-12-25.

Symptom: the K-113 prevention rule (a test job that runs `pytest` must install `requirements.txt` first) was the first manual item in `reports/no-automated-guard.md`. A new test job in this repository could run `pytest` after installing only the runner, and no audit check failed.

Status: closed.

Cause (K-114): P99 checked only exact pins in `requirements.txt` and P41 checked only that the test runner was installed; no rule inspected the workflows in `KingVacua/pre-push-audit` themselves for a `requirements.txt` install step before `pytest`. K-113 was recorded with `Guard: manual` and stayed in `reports/no-automated-guard.md`.

Evidence: `reports/no-automated-guard.md` named K-113 first with reason `no automated rule yet requires a test job to install requirements.txt; P99 checks the pins and P41 checks the test runner only`; no script in `scripts/` read `requirements.txt` install steps in this repository's workflows, and `scripts/check_all.py` had no rule for it.

Fixed by: added `scripts/check_test_requirements.py` (rule P106) and `tests/test_test_requirements.py` with fixture `tests/fixtures/test_requirements/ci_pytest_without_requirements.yml`; wired P106 into `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml`; added README rule and script rows, `docs/OPERATIONS.md` and `docs/SERVICE-RUNBOOK.md` notes, and a row in `reports/guard-breaks-2026-12-17.md`; updated K-113 to `Guard: P106` and regenerated `reports/no-automated-guard.md` and `docs/RUNBOOK.md`.

Did not work: leaving K-113 manual; checking only that pytest is installed; skipping an unreadable or malformed workflow; weakening P41 or P99.

Guard: P106 - `scripts/check_test_requirements.py` scans the workflows in `KingVacua/pre-push-audit` itself, fails a job that runs `pytest` with no earlier `requirements.txt` install step in the same job, fails loud when a workflow file cannot be read, parsed or checked, and prints 0 findings on a clean tree; `tests/test_test_requirements.py::TestRequirementsP106Test` proves the failing fixture, the passing workflow, the install-order cases, unreadable and malformed files, and `check_all` wiring.

Prevention (K-114): every test job that runs `pytest` must install the repository's pinned `requirements.txt` in an earlier step in the same job (`python -m pip install -r requirements.txt`) before `pytest`, and P106 must run in the normal audit path. Never leave a numbered prevention rule manual in `reports/no-automated-guard.md` once its guard is built; delete the item only after the guard runs in `scripts/check_all.py` and the audit workflow. Run `python3 scripts/check_test_requirements.py . --repo-name KingVacua/pre-push-audit`, `python3 -m unittest tests.test_test_requirements tests.test_guard_breaks`, `python3 scripts/knowledge_check.py --write-report`, `python3 scripts/make_runbook.py`, `python3 scripts/check_all.py . --repo-name KingVacua/pre-push-audit --skip-p26`, `python3 scripts/knowledge_check.py`, `python3 scripts/runbook_check.py`, `python3 scripts/operations_check.py` and `python3 scripts/check_doc_commands.py . --repo-name KingVacua/pre-push-audit` after changing this rule or the guard.

## 2026-12-25 - organizer commit lookup rule stayed manual because no guard read the organizer host or workflow (K-115) - pre-push-audit

Seen: 2026-12-25.

Symptom: the K-102 prevention rule (branch commits from `GET /repos/{owner}/{repo}/commits?sha=<branch>&per_page=1` with a URL-encoded branch, and a workflow capture that prints the organizer error before exit 2) was the first manual item in `reports/no-automated-guard.md`. A change back to `/commits/{branch}`, a raw branch name or a bare `$(...)` capture could pass every audit check.

Status: closed.

Cause (K-115): the organisation host and report workflow were covered only by repository unit tests named in K-102's manual guard reason. No checker script in `scripts/` read `scripts/organizer_hosts.py`, `.github/workflows/organizer-report.yml` or the fake-transport test, so `scripts/check_all.py` and the audit workflows had no rule for K-102. The unit test also used a branch `fix/old#1` without `+`, so the `+` encoding case was not exercised.

Evidence: `reports/no-automated-guard.md` named K-102 first with the `Guard: manual` reason; `scripts/check_all.py` had no P107 entry and `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` had no organizer commit lookup step. `tests/test_repo_organizer.py::OnReportTest.test_branch_names_with_slashes_are_url_encoded` listed only `fix/old#1` and did not cover `+`.

Fixed by: added `scripts/check_organizer_commit_guard.py` (rule P107) and `tests/test_organizer_commit_guard.py`, with fixtures `tests/fixtures/organizer_commit/wrong_endpoint_hosts.py`, `raw_branch_hosts.py`, `correct_hosts.py` and `workflow_missing_error_print.yml`. P107 checks the host for `/commits/{branch}`, the `/commits?sha=<branch>&per_page=1` query, `urllib.parse.quote(name, safe="")` and its use in the commit call; checks the workflow for `if ! output=$(...); then printf '%s\n' "$output"; exit 2; fi`; and requires the fake-transport test to have a branch with `/`, `#` and `+`, `unexpected URL` and `%2B`. Updated the test branch to `fix/old#1+2`; wired P107 into `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml`; added README rule and script rows, `docs/OPERATIONS.md` and `docs/SERVICE-RUNBOOK.md` notes, and a row in `reports/guard-breaks-2026-12-17.md`; updated K-102 to `Guard: P107` and regenerated `reports/no-automated-guard.md` and `docs/RUNBOOK.md`.

Did not work: leaving K-102 manual; relying only on unit tests that do not inspect the host or workflow; keeping the fake-transport branch without `+`; skipping an unreadable or malformed host or workflow file; weakening any existing check or touching another repository.

Guard: P107 - `scripts/check_organizer_commit_guard.py` checks the host lookup, workflow print path and fake-transport test in `KingVacua/pre-push-audit`, fails loud when a checked file cannot be read, parsed or checked, skips other repositories, and prints 0 findings on a clean tree; `tests/test_organizer_commit_guard.py::OrganizerCommitP107Test` proves the wrong-endpoint, raw-branch, missing-print, bare-capture and unreadable cases, the correct fixture and the `check_all` wiring.

Prevention (K-115): read branch commits from `GET /repos/{owner}/{repo}/commits?sha=<branch>&per_page=1` and URL-encode the branch name with `urllib.parse.quote(name, safe="")`; never assume `/commits/{branch}` returns a list. In a workflow, never put a command whose error line must be seen inside a bare `$(...)` under `set -e`: capture it with `if ! output=$(...); then printf '%s\n' "$output"; exit 2; fi` and test that print path. Keep a fake-transport test that raises on unexpected URLs and includes a branch with `/`, `#` and `+`, and keep P107 in the normal audit path. Run `python3 scripts/check_organizer_commit_guard.py . --repo-name KingVacua/pre-push-audit`, `python3 -m unittest tests.test_organizer_commit_guard tests.test_repo_organizer tests.test_repo_organizer_report tests.test_guard_breaks`, `python3 scripts/knowledge_check.py --write-report`, `python3 scripts/make_runbook.py`, `python3 scripts/check_all.py . --repo-name KingVacua/pre-push-audit --skip-p26`, `python3 scripts/knowledge_check.py`, `python3 scripts/runbook_check.py`, `python3 scripts/operations_check.py` and `python3 scripts/check_doc_commands.py . --repo-name KingVacua/pre-push-audit` after changing the organizer host, its workflow or this rule.

## 2026-12-25 - launch gate rule stayed manual because its checker lived only in vacua-site (K-116) - pre-push-audit

Seen: 2026-12-25.

Symptom: the K-87 prevention rule (one shared front skip gate for every launch-gated scheduled workflow, with one plain `SKIP` line naming every missing value, exit 0 with no network call, and every later step guarded on its ready output) was the first manual item in `reports/no-automated-guard.md`. A launch-gated workflow could lose its gate, run network work before it, leave a dependent step unguarded, omit a missing value from the skip line, or let the helper skip while every value was set, and this repository's audit would pass.

Status: closed.

Cause (K-116): the helper `scripts/launch_gate.py`, the checker `scripts/launch_gate_check.py` and the tests `tests/test_launch_gate.py` lived only in `KingVacua/vacua-site`, which its owner holds. No checker in `KingVacua/pre-push-audit` read a target repository's launch gate helper, catalog or scheduled workflows by path, so `scripts/check_all.py` and the audit workflows had no P rule for K-87. K-87 was recorded with `Guard: manual`.

Evidence: `reports/no-automated-guard.md` named K-87 first with reason `scripts/launch_gate_check.py, scripts/launch_gate.py and tests/test_launch_gate.py live in KingVacua/vacua-site, not in this repository; run the check there after changing any gated workflow`; `scripts/check_all.py` had no P108 entry and `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` had no launch gate step.

Fixed by: added `scripts/check_launch_gate.py` (rule P108) and `tests/test_launch_gate_guard.py`, with fixtures `tests/fixtures/launch_gate/correct_workflow.yml`, `launch_gate.py`, `launch_gate_missing_value_not_named.py`, `launch_gate_skips_when_all_set.py`, `network_before_gate.yml`, `unguarded_step.yml`, `no_gate.yml`, `unnamed_value.yml` and `plain_scheduled.yml`. P108 applies to a checkout with a shared launch gate helper, launch gate doc or gate step (and fails loud for `KingVacua/vacua-site` when the helper is missing), reads its `WORKFLOW_SPECS` catalog, runs the helper with clean temp `GITHUB_OUTPUT` and `GITHUB_STEP_SUMMARY` and no launch values, and checks the workflow structure; it fails the five modes, a malformed catalog, and unreadable or malformed helper or workflow files, and passes a clean fixture and the real `KingVacua/vacua-site` checkout by path without editing it. Wired P108 into `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml`; added README rule and script rows, `docs/OPERATIONS.md` and `docs/SERVICE-RUNBOOK.md` notes, and a row in `reports/guard-breaks-2026-12-17.md`; updated K-87 to `Guard: P108` and regenerated `reports/no-automated-guard.md` and `docs/RUNBOOK.md`.

Did not work: leaving K-87 manual; relying on a checker that existed only in a repository whose owner holds it; editing `KingVacua/vacua-site`; checking only workflow YAML without running the helper; skipping an unreadable or malformed checked file; weakening any existing check.

Guard: P108 - `scripts/check_launch_gate.py` checks a target repository's launch gate helper, catalog and scheduled workflows by path, fails the five modes, fails loud when a checked file cannot be read, parsed or checked, skips a repository with no shared launch gate, and prints 0 findings on the clean fixture and the real `KingVacua/vacua-site` checkout; `tests/test_launch_gate_guard.py::LaunchGateP108Test` proves each failure fixture, the correct workflow, unreadable and malformed cases, and `check_all` wiring.

Prevention (K-116): every scheduled workflow that needs a launch value starts with one shared skip gate as its first step after checkout; the gate prints one `SKIP <workflow>: needs <names>.` line, names every missing value in the step summary, exits 0 with no network call, and guards every later step on `steps.<gate_id>.outputs.ready == 'true'`. Keep a cross-repo checker that reads target workflows by path, runs the helper with clean output files, and fails a missing value not named, network work before the gate, a skip while every value is set, an unguarded dependent step, or a gated workflow with no skip step. Run `python3 scripts/check_launch_gate.py <repo-root> --repo-name KingVacua/vacua-site`, `python3 -m unittest tests.test_launch_gate_guard tests.test_guard_breaks`, `python3 scripts/knowledge_check.py --write-report`, `python3 scripts/make_runbook.py`, `python3 scripts/check_all.py . --repo-name KingVacua/pre-push-audit --skip-p26`, `python3 scripts/knowledge_check.py`, `python3 scripts/runbook_check.py`, `python3 scripts/operations_check.py` and `python3 scripts/check_doc_commands.py . --repo-name KingVacua/pre-push-audit` after changing a launch-gated workflow, the shared helper or this rule. Never edit a target repository whose owner holds it; read it by path only.

## 2026-12-25 - redirected error guard rule stayed manual because no guard read redirected log steps (K-117) - pre-push-audit

Seen: 2026-12-25.

Symptom: the K-64 prevention rule (use `set +e` around a redirected command, capture its exit code, print the captured log before exiting, and delete temporary apply workflows after use) was the first manual item in `reports/no-automated-guard.md`. A temporary apply workflow that ran a redirected subshell under outer `-e` could exit at that line and hide its own error log while every audit check passed.

Status: closed.

Cause (K-117): the temporary apply workflow pattern was recorded with `Guard: manual` because temporary apply workflows are removed after use. No checker in `scripts/` read workflow steps for a redirected log command whose outer shell had errexit on, so `scripts/check_all.py` and the audit workflows had no P rule for K-64. P56 caught only a temporary apply workflow name on the default branch, and P44 caught only `pipefail` under `sh`.

Evidence: `reports/no-automated-guard.md` named K-64 first with reason `a temporary apply workflow must disable outer errexit around redirected commands and print the captured log; temporary apply workflows are removed after use`; `scripts/check_all.py` had no P109 entry and `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` had no redirected log step. The real K-64 shape is in `tests/fixtures/red_runs/causes_followup/runs/KingVacua__example-repo.json` run 8010 job 9010: `set -uo pipefail`, `( ... ) > /tmp/apply.log 2>&1`, `code=$?`, then `cat /tmp/apply.log` and `exit "$code"` inside an outer `/usr/bin/bash -e` step.

Fixed by: added `scripts/check_redirected_log_guard.py` (rule P109) and `tests/test_redirected_log_guard.py`, with fixtures `tests/fixtures/redirected_log/correct_workflow.yml`, `hidden_error.yml`, `missing_capture.yml`, `missing_print.yml`, `print_after_exit.yml`, `ignored_capture.yml` and `plain_redirect.yml`. P109 reads every workflow in a checkout and checks each step that redirects stdout and stderr to a log and then captures `$?` or prints the log: it fails a redirected command under outer errexit with no `set +e`, a missing exit-code capture, a missing log print before exit, a log printed after an exit, and a captured exit code that is never checked or returned; a plain log writer with no capture or print is skipped, and unreadable, malformed or structurally broken workflows fail loud. It reported 0 findings on all 18 contract checkouts, including `KingVacua/vacua-site` read by path only. Wired P109 into `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml`; added README rule and script rows, `docs/OPERATIONS.md` and `docs/SERVICE-RUNBOOK.md` notes, and a row in `reports/guard-breaks-2026-12-17.md`; updated K-64 to `Guard: P109` and regenerated `reports/no-automated-guard.md` and `docs/RUNBOOK.md`.

Did not work: leaving K-64 manual; relying on P56, which only rejects a temporary apply workflow name on the default branch; checking only that `pipefail` is not used under `sh`; skipping a workflow that cannot be read, parsed or checked; weakening any existing check or editing another repository.

Guard: P109 - `scripts/check_redirected_log_guard.py` checks every workflow step that redirects output to a log and captures `$?` or prints it, fails the five hiding modes, fails loud when a workflow cannot be read, parsed or checked, skips a plain log writer, and prints 0 findings on a clean checkout; `tests/test_redirected_log_guard.py::RedirectedLogP109Test` proves each failure fixture, the correct workflow, the plain log writer, shell cases, unreadable and malformed cases, the CLI and `check_all` wiring.

Prevention (K-117): in a workflow step that redirects a command or subshell to a log file, put `set +e` before the redirected command, capture its exit code with `code=$?` right after it, print the captured log before any exit, and check or return that exit code so a failure stays nonzero. Do not run a redirected subshell under an outer `-e` shell, and do not delete or weaken the guard when a temporary apply workflow is removed. Run `python3 scripts/check_redirected_log_guard.py <repo-root> --repo-name KingVacua/<repo>`, `python3 -m unittest tests.test_redirected_log_guard tests.test_guard_breaks`, `python3 scripts/knowledge_check.py --write-report`, `python3 scripts/make_runbook.py`, `python3 scripts/check_all.py . --repo-name KingVacua/pre-push-audit --skip-p26`, `python3 scripts/knowledge_check.py`, `python3 scripts/runbook_check.py`, `python3 scripts/operations_check.py` and `python3 scripts/check_doc_commands.py . --repo-name KingVacua/pre-push-audit` after changing a redirected log step or this rule. P56 still blocks a temporary apply or import workflow name on the default branch.

## 2026-12-25 - bundle guard rule stayed manual because no guard checked git bundle steps (K-118) - pre-push-audit

Seen: 2026-12-25.

Symptom: the K-63 prevention rule (build and verify the git bundle in the same job that fetches it, keep all part files in the branch and fail when the part glob is empty or the decoded bundle is empty, and delete temporary apply workflows after use) was the first manual item in `reports/no-automated-guard.md`. A temporary apply workflow could fetch a missing, truncated or unverified bundle while every audit check passed.

Status: closed.

Cause (K-118): the temporary apply workflow pattern was recorded with `Guard: manual` because temporary apply workflows are removed after use. No checker in `scripts/` read workflow jobs for a bundle fetch and required a same-job build, `git bundle verify`, a part-glob empty check, a non-empty decoded bundle check, or part files kept in the branch, so `scripts/check_all.py` and the audit workflows had no P rule for K-63. P56 caught only a temporary apply workflow name on the default branch.

Evidence: `reports/no-automated-guard.md` named K-63 first with reason `a temporary apply workflow must rebuild the complete git bundle in the same job and verify it before fetching; temporary apply workflows are removed after use, so no narrow repository rule applies`; `scripts/check_all.py` had no P110 entry and `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` had no bundle guard step. The real K-63 shape is in commit `ca4c2c7` `.github/workflows/apply-p50.yml`: part files under `p50-parts/part-*` decoded to `/tmp/p50.bundle` and fetched with `git fetch /tmp/p50.bundle`, with no `git bundle verify`, no part-glob guard and no non-empty check.

Fixed by: added `scripts/check_bundle_guard.py` (rule P110) and `tests/test_bundle_guard.py`, with fixtures `tests/fixtures/bundle_guard/correct_workflow.yml`, `plain_workflow.yml`, `missing_build.yml`, `missing_verify.yml`, `verify_after_fetch.yml`, `missing_part_guard.yml`, `missing_empty_check.yml`, `missing_parts.yml`, `empty_part.yml`, `split_job.yml`, `p50-parts/part-00`, `p50-parts/part-01` and `empty-parts/part-00`. P110 reads every workflow in a checkout and checks each job that fetches, pulls or clones a `.bundle` file: it fails a fetch with no same-job build, no `git bundle verify` before the fetch, verify after the fetch, no empty part-glob guard, no `[ -s <bundle> ]` check after a decode, a part glob with no files in the branch, an empty part file, a build in another job, and unreadable, malformed or structurally broken workflows; a job or workflow with no bundle fetch is skipped. It reported 0 findings on all 18 contract checkouts, including `KingVacua/vacua-site` read by path only. Wired P110 into `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml`; added README rule and script rows, `docs/OPERATIONS.md` and `docs/SERVICE-RUNBOOK.md` notes, and a row in `reports/guard-breaks-2026-12-17.md`; updated K-63 to `Guard: P110` and regenerated `reports/no-automated-guard.md` and `docs/RUNBOOK.md`.

Did not work: leaving K-63 manual; relying on P56, which only rejects a temporary apply workflow name on the default branch; checking only that a bundle file exists; skipping a workflow that cannot be read, parsed or checked; weakening any existing check or editing another repository.

Guard: P110 - `scripts/check_bundle_guard.py` checks every workflow job that fetches, pulls or clones a `.bundle` file, fails the eight missing or broken bundle guard modes, fails loud when a workflow cannot be read, parsed or checked, skips a workflow with no bundle fetch, and prints 0 findings on a clean checkout; `tests/test_bundle_guard.py::BundleP110Test` proves each failure fixture, the correct workflow and part files, the plain workflow, created and variable bundle paths, unreadable and malformed cases, the CLI and `check_all` wiring.

Prevention (K-118): build the git bundle in the same job that fetches it, either with `git bundle create <bundle>` or by decoding the part files, fail before the loop when the part glob matches no files, fail when the decoded bundle is empty with `[ -s <bundle> ]`, run `git bundle verify <bundle>` before the fetch, and keep every part file in the branch. Do not fetch a `.bundle` file without a same-job build and verify, and do not delete or weaken the guard when a temporary apply workflow is removed. Run `python3 scripts/check_bundle_guard.py <repo-root> --repo-name KingVacua/<repo>`, `python3 -m unittest tests.test_bundle_guard tests.test_guard_breaks`, `python3 scripts/knowledge_check.py --write-report`, `python3 scripts/make_runbook.py`, `python3 scripts/check_all.py . --repo-name KingVacua/pre-push-audit --skip-p26`, `python3 scripts/knowledge_check.py`, `python3 scripts/runbook_check.py`, `python3 scripts/operations_check.py` and `python3 scripts/check_doc_commands.py . --repo-name KingVacua/pre-push-audit` after changing a bundle workflow or this rule. P56 still blocks a temporary apply or import workflow name on the default branch.

## 2026-12-25 - scheduled adaptive retry rule stayed manual because K-62 was only classified (K-119) - pre-push-audit

Seen: 2026-12-25.

Symptom: the K-62 prevention rule (keep the scheduled adaptive request retryable; do not add a broad retry that hides a real 4xx or test failure) was the first manual item in `reports/no-automated-guard.md`. A change that removed the schedule trigger or added a broad retry around the adaptive request or its test commands could pass every audit check.

Status: closed.

Cause (K-119): K-62 was a transient external gateway 502 in `KingVacua/VacuaInterval`'s `book-vacua-adaptive.yml`. `scripts/red_runs.py` matched the HTTP 502 text and named K-62, but no checker read the adaptive workflow and `projects/BOOK-VACUA/adaptive/automation.py` by path for the prevention rule, so `scripts/check_all.py` and the audit workflows had no P rule for K-62. K-62 was recorded with `Guard: manual`.

Evidence: `reports/no-automated-guard.md` named K-62 first with reason `transient external gateway failure; no repository rule can prevent it`; `scripts/check_all.py` had no P111 entry and `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` had no scheduled retry guard step. The real K-62 shape is run 47717248255 in `book-vacua-adaptive.yml` on `main`: `urllib.error.HTTPError: HTTP Error 502: Bad Gateway`. Current `main` of `KingVacua/VacuaInterval` (`4abe14c`) keeps the `schedule` trigger and `automation.py` has no broad retry or exception catch around `api()`.

Fixed by: added `scripts/check_scheduled_retry_guard.py` (rule P111) and `tests/test_scheduled_retry_guard.py`, with fixtures `tests/fixtures/scheduled_retry/correct_workflow.yml`, `correct_automation.py`, `narrow_retry.py`, `missing_schedule.yml`, `broad_http_retry.py`, `catch_all_retry.py`, `swallow_test_failure.yml`, `retry_test_loop.yml`, `continue_on_error.yml` and `plain_workflow.yml`. P111 reads `book-vacua-adaptive.yml` and `projects/BOOK-VACUA/adaptive/automation.py` by path only: it fails a workflow with no `schedule` trigger, a workflow that hides a test failure with `|| true`, `continue-on-error: true` or a retry loop around a test command, an HTTP retry with no 429/500/502/503/504 status filter, a broad `except Exception` or bare `except` retry, missing adaptive files on `KingVacua/VacuaInterval`, and unreadable, malformed or structurally broken files; a repository with neither adaptive file is skipped. It reported 0 findings on all 18 contract checkouts, including `KingVacua/vacua-site` and `KingVacua/VacuaInterval` read by path only, never edited. Wired P111 into `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml`; added README rule and script rows, `docs/OPERATIONS.md` and `docs/SERVICE-RUNBOOK.md` notes, and a row in `reports/guard-breaks-2026-12-17.md`; updated K-62 to `Guard: P111` and regenerated `reports/no-automated-guard.md` and `docs/RUNBOOK.md`.

Did not work: leaving K-62 manual; relying only on `scripts/red_runs.py`, which classifies a 502 but does not check the prevention rule; requiring an internal retry in `automation.py` when the code has none and the next schedule is the retry; skipping an unreadable, malformed or missing checked file; weakening any existing check or editing another repository.

Guard: P111 - `scripts/check_scheduled_retry_guard.py` checks the adaptive workflow and automation script in `KingVacua/VacuaInterval` for a `schedule` trigger, no hidden test failure, and no broad HTTP or catch-all retry, fails loud on missing or malformed files, skips other repositories, and prints 0 findings on a clean checkout; `tests/test_scheduled_retry_guard.py::ScheduledRetryP111Test` proves each failure fixture, the correct and narrow-retry cases, unreadable and malformed cases, the CLI and `check_all` wiring.

Prevention (K-119): keep the `book-vacua-adaptive.yml` `schedule` trigger so a transient request failure is retried by the next scheduled run; never hide a real 4xx or test failure behind a broad retry. If `automation.py` retries an HTTP request, retry only 429, 500, 502, 503 and 504 and re-raise every other status; never retry a test command or mask its exit with `|| true` or `continue-on-error: true`. Run `python3 scripts/check_scheduled_retry_guard.py <repo-root> --repo-name KingVacua/<repo>`, `python3 -m unittest tests.test_scheduled_retry_guard tests.test_guard_breaks`, `python3 scripts/knowledge_check.py --write-report`, `python3 scripts/make_runbook.py`, `python3 scripts/check_all.py . --repo-name KingVacua/pre-push-audit --skip-p26`, `python3 scripts/knowledge_check.py`, `python3 scripts/runbook_check.py`, `python3 scripts/operations_check.py` and `python3 scripts/check_doc_commands.py . --repo-name KingVacua/pre-push-audit` after changing the adaptive workflow, its automation or this rule.

## 2026-12-25 - bridge readiness rule stayed manual because K-61 was only classified (K-120) - pre-push-audit

Seen: 2026-12-25.

Symptom: the K-61 prevention rule (start the bridge and wait for its readiness endpoint to return HTTP 200 with status `ready` before running the smoke test; include the response code/body in the failure message) was the first manual item in `reports/no-automated-guard.md`. A change that removed the readiness gate, ran the probe before `/readyz`, or broke the server readiness response could pass every audit check.

Status: closed.

Cause (K-120): K-61 was a bridge readiness failure in `KingVacua/VacuaInterval`'s `book-vacua-bridge-tests.yml` pull request run. `scripts/red_runs.py` matched the readiness `RuntimeError` text and named K-61, but no checker read the bridge workflow, `projects/BOOK-VACUA/bridge/smoke.py` and `projects/BOOK-VACUA/bridge/server.py` by path for the prevention rule, so `scripts/check_all.py` and the audit workflows had no P rule for K-61. K-61 was recorded with `Guard: manual`.

Evidence: `reports/no-automated-guard.md` named K-61 first with reason `the branch owner must check the bridge readiness handler and smoke test setup before merging.`; `scripts/check_all.py` had no P112 entry and `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` had no bridge readiness guard step. The real K-61 shape is run 46108924134 in `book-vacua-bridge-tests.yml` on pull request branch `bridge/live-head-check`: `RuntimeError: Readiness not reported ready` at `projects/BOOK-VACUA/bridge/smoke.py` line 37. Current `main` of `KingVacua/VacuaInterval` (`4abe14c`) builds the snapshot before `smoke.py`, waits for `/healthz`, checks `/readyz` for HTTP 200 and JSON status `ready` before the MCP probe, and the server returns `ready` with HTTP 200 only when readiness passes.

Fixed by: added `scripts/check_bridge_ready_guard.py` (rule P112) and `tests/test_bridge_ready_guard.py`, with fixtures `tests/fixtures/bridge_ready/correct_workflow.yml`, `correct_smoke.py`, `correct_server.py`, `plain_workflow.yml`, `missing_bridge_core.yml`, `wrong_order.yml`, `no_ready_endpoint.py`, `probe_before_ready.py`, `no_wait.py`, `no_start.py`, `accepts_any_status.py`, `accepts_any_body.py`, `generic_raise.py`, `server_always_ready.py`, `server_200_not_ready.py`, `server_503_ready.py` and `server_missing_readyz.py`. P112 reads the workflow, smoke script and server by path only: it fails a smoke step with no earlier `bridge_core.py` step or in the wrong order, a smoke script with no bridge start or bounded wait, a probe before `/readyz`, a readiness check missing HTTP 200 or JSON status `ready`, a missing `RuntimeError` readiness failure, a server with no `/readyz` or that reports ready with the wrong status code, missing bridge files on `KingVacua/VacuaInterval`, and unreadable, malformed or structurally broken files; a repository with none of the bridge files is skipped. It reported 0 findings on all 18 contract checkouts, including `KingVacua/vacua-site` and `KingVacua/VacuaInterval` read by path only, never edited. Wired P112 into `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml`; added README rule and script rows, `docs/OPERATIONS.md` and `docs/SERVICE-RUNBOOK.md` notes, and a row in `reports/guard-breaks-2026-12-17.md`; updated K-61 to `Guard: P112` and regenerated `reports/no-automated-guard.md` and `docs/RUNBOOK.md`.

Did not work: leaving K-61 manual; relying only on `scripts/red_runs.py`, which classifies the readiness RuntimeError but does not check the prevention rule; checking only the workflow or only the server; skipping an unreadable, malformed or missing checked file; weakening any existing check or editing another repository.

Guard: P112 - `scripts/check_bridge_ready_guard.py` checks the bridge workflow, smoke script and server in `KingVacua/VacuaInterval` for `bridge_core.py` before `smoke.py`, a bridge start and bounded wait before `/readyz`, readiness HTTP 200 with JSON status `ready` before the probe, a `RuntimeError` readiness failure with response code/body checks, and server 200 `ready` versus 503 `not_ready`; it fails loud on missing or malformed files, skips other repositories, and prints 0 findings on a clean checkout; `tests/test_bridge_ready_guard.py::BridgeReadyP112Test` proves each failure fixture, the correct case, unreadable and malformed cases, the CLI and `check_all` wiring.

Prevention (K-120): start the bridge and wait for its readiness endpoint to return HTTP 200 with status `ready` before running the smoke test; include the response code/body in the failure message, and keep the server `/readyz` response at HTTP 200 with status `ready` only when readiness passes and 503 with `not_ready` otherwise. Run `python3 scripts/check_bridge_ready_guard.py <repo-root> --repo-name KingVacua/<repo>`, `python3 -m unittest tests.test_bridge_ready_guard tests.test_guard_breaks`, `python3 scripts/knowledge_check.py --write-report`, `python3 scripts/make_runbook.py`, `python3 scripts/check_all.py . --repo-name KingVacua/pre-push-audit --skip-p26`, `python3 scripts/knowledge_check.py`, `python3 scripts/runbook_check.py`, `python3 scripts/operations_check.py` and `python3 scripts/check_doc_commands.py . --repo-name KingVacua/pre-push-audit` after changing the bridge workflow, its smoke script, its server or this rule.


## 2026-12-26 - pytest exit 5 blocked pushes in repos with no Python tests (K-121) - pre-push-audit

Seen: 2026-12-26.

Symptom: a repository with no collected Python tests made `pytest` exit 5, and the pre-push hook treated that as a failing test run, blocking pushes even when every other check passed. Three Godot hook tests failed with `pytest exited 5` / `pytest failed — failing tests: no tests ran`.

Status: closed.

Cause (K-121): the hook's pytest branch did not distinguish pytest exit 5 (no tests collected) from a real failure. `scripts/red_runs.py` could not prevent it because no checker read `hooks/pre-push-audit.sh` for the exit-5 skip rule, so `scripts/check_all.py` and the audit workflows had no P rule for K-121. K-121 was recorded with `Guard: manual`.

Evidence: `tests/test_pre_push_hook.py` had three failing Godot tests (`test_godot_gate_runs_both_checks_when_present`, `test_godot_gate_skips_without_game_checks`, `test_godot_gate_can_be_disabled`) whose temp repos have an empty `tests/` directory and real pytest exits 5; `hooks/pre-push-audit.sh` `check_tests()` ran `pytest -q` and fell through to `record FAIL "tests" "$label exited $STEP_STATUS"`. Current `main` of `KingVacua/pre-push-audit` (`4909ed6`) kept that behavior.

Fixed by: added the pytest exit-5 skip to `hooks/pre-push-audit.sh` (`if [ "$label" = "pytest" ] && [ "$STEP_STATUS" -eq 5 ]; then record SKIP "tests" ...; warn "no Python tests were found (pytest exit 5) ..."; return 0; fi`) before `if step_ok; then`, and added `scripts/check_godot_pytest_skip_guard.py` (rule P113) with `tests/test_godot_pytest_skip_guard.py`, plus `tests/fixtures` coverage via the test mutations. P113 reads the hook by path only: it fails a hook with no pytest selection, no unittest fallback, no failure path with `record FAIL "tests" "$label exited $STEP_STATUS"` and `show_failures "$STEP_OUT" 20`, no pytest exit-5 skip, a skip without a SKIP row or visible line, or a skip placed after `if step_ok`; a repository without the hook is skipped (except the canonical one); missing, unreadable or truncated files fail loud. It reported 0 findings on the canonical checkout. Wired P113 into `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml`; added README rule and script rows, `docs/OPERATIONS.md` and `docs/SERVICE-RUNBOOK.md` notes, and a row in `reports/guard-breaks-2026-12-17.md`; updated K-121 to `Guard: P113` and regenerated `reports/no-automated-guard.md` and `docs/RUNBOOK.md`.

Did not work: leaving K-121 manual; relying only on `scripts/red_runs.py`, which cannot check the prevention rule; skipping pytest exit 5 silently; weakening any Godot check or any other check; turning the hook off.

Guard: P113 - `scripts/check_godot_pytest_skip_guard.py` checks `hooks/pre-push-audit.sh` for the pytest branch, the unittest fallback, the failure path, the pytest exit-5 skip with `[ "$label" = "pytest" ] && [ "$STEP_STATUS" -eq 5 ]`, the SKIP row, the visible "no Python tests were found" line and their order before `if step_ok`; it fails loud on missing or malformed files, skips other repositories, and prints 0 findings on a clean checkout; `tests/test_godot_pytest_skip_guard.py::GodotPytestSkipP113Test` proves each failure fixture, the correct case, unreadable and malformed cases, the CLI and `check_all` wiring.

Prevention (K-121): treat pytest exit 5 as "this repository has no Python tests": print one visible line saying no Python tests were found, record a SKIP row for the tests gate, and still block on exit 1, 2, 4, missing pytest and any failing Godot check. Run `python3 scripts/check_godot_pytest_skip_guard.py <repo-root> --repo-name KingVacua/<repo>`, `python3 -m unittest tests.test_pre_push_hook tests.test_godot_pytest_skip_guard tests.test_guard_breaks`, `python3 scripts/knowledge_check.py --write-report`, `python3 scripts/make_runbook.py`, `python3 scripts/check_all.py . --repo-name KingVacua/pre-push-audit --skip-p26`, `python3 scripts/knowledge_check.py`, `python3 scripts/runbook_check.py`, `python3 scripts/operations_check.py` and `python3 scripts/check_doc_commands.py . --repo-name KingVacua/pre-push-audit` after changing the hook or this rule.

## 2026-12-26 - stale pre-push hook shipped in 16 repositories after the P113 fix (K-122) - pre-push-audit

Seen: 2026-12-26.

Symptom: after PR #277 merged the P113 pytest exit-5 skip into `hooks/pre-push-audit.sh` on `KingVacua/pre-push-audit` main, the `workflow checker` run `51909453045` went red on step 38 "Check every repository" because 16 repositories still carried the old 32722-byte hook instead of the canonical 32941-byte copy. `KingVacua/Orca` already matched and was left untouched.

Status: closed.

Cause (K-122): the canonical hook changed (P113 added the pytest exit-5 skip) but the shared copy in 16 repositories was not updated in the same change: ApollyonCore, Helios, StepOne, Stocks-Financial, VacuaInterval, VacuaInterval-Canon, VacuaInterval-GraphicNovel, VacuaInterval-RiftWardens, apollyon-core, db-hygiene-audit, my-device, vacua-bridge, vacua-inbox, vacua-prompt-library, vacua-site held the old 32722-byte hook (missing the 6-line pytest exit-5 block), and `KingVacua/automations` held a near-copy with one extra space on line 290 and no trailing newline. `scripts/check_shared_drift.py` (P57/P65) compares every shared file byte-for-byte against canonical `KingVacua/pre-push-audit` main and reported the drift on step 38. No checker could repair it; the sync had to be applied per repository.

Evidence: run `51909453045` on `KingVacua/pre-push-audit` main (SHA `c946e5765dfe23dafa11cbcb4084ae7543e2f78e`) failed only on step 38; `scripts/check_shared_drift.py` listed `hooks/pre-push-audit.sh` drift in the 16 repositories; byte sizes were 32722 (old) vs 32941 (canonical, sha256 `332d2efdbd5a320f704f0cecc589b8e1e662a27b3e93ce85445e715ae7e9ff6b`).

Fixed by: synced the canonical hook (32941 bytes, sha256 `332d2efdbd5a320f704f0cecc589b8e1e662a27b3e93ce85445e715ae7e9ff6b`) to all 16 repositories via SSH deploy-key push, one commit per repository with message `P113: sync canonical pre-push hook (pytest exit 5 skip)`, hook file only. `KingVacua/Orca` was already canonical and left untouched. `KingVacua/ApollyonCore` required a rebase onto the remote's truncated-base64 commit before the normal push landed. Temporary per-repository deploy keys were deleted after the sync.

Did not work: reusing one SSH deploy key across repositories (GitHub rejects a key already in use on another repository); `GITHUB_CREATE_OR_UPDATE_FILE_CONTENTS` and `GITHUB_COMMIT_MULTIPLE_FILES` could not carry the 32 KB hook in one call (content limit ~6 KB) and the inlined base64 was truncated; force-pushing to protected `main` was declined, so ApollyonCore needed a rebase onto the remote tip instead.

Guard: P57 - `scripts/check_shared_drift.py` compares every shared file byte-for-byte against canonical `KingVacua/pre-push-audit` main and fails on any drift, missing copy, or unlisted copy; runs as step 38 "Check every repository" in `.github/workflows/check-workflows.yml`.

Prevention (K-122): whenever `hooks/pre-push-audit.sh` changes on canonical main, sync the canonical copy to every repository that ships it and rerun `python3 scripts/check_shared_drift.py <canonical-root> --clones clones` (or the workflow checker step 38) before declaring the change done; a repository whose hook differs from canonical by even one byte blocks the push. Run `python3 scripts/check_shared_drift.py . --repo-name KingVacua/pre-push-audit --skip-p26` and `python3 scripts/knowledge_check.py` after editing this file.

## 2026-12-26 - site PR #174 failed the permission allowlist test on two new daily workflows (K-123) - vacua-site

Seen: 2026-12-26.

Symptom: site PR #174 failed the site's Unit tests job and the pre-push audit job on tests/test_live_watch.py::test_other_workflows_have_no_write_permissions with AssertionError ('fix-library-stale.yml', 'issues', 'write').

Status: closed.

Cause (K-123): the two new daily workflows needed write scopes, and the site's permission test allows write scopes only through explicit named maps per workflow. The new workflows were not in that map, so the whole suite failed. The general rule: a new workflow with any write scope breaks a strict permission allowlist until it is named.

Evidence: vacua-site PR #174 run 51994712000 job 160760776810 (Unit tests) and run 51994712011 job 160760776897 (audit); local pytest of that test failed with the assertion above.

Fixed by: an exact named permissions map for the two new workflows in tests/test_live_watch.py, every other workflow left strict; merged in site PR #174, site main 8fb05076dd748cdd0e86f029e11aad8a0cca9fa1.

Did not work: widening the allowlist globally; dropping the needed write scopes; skipping the failure.

Guard: manual - `tests/test_live_watch.py::test_other_workflows_have_no_write_permissions`

Prevention (K-123): when adding a workflow that needs a write scope, add its exact job permissions to the named map in the same change and run the permission test, then the full site tests and the pre-push audit, before merging; never loosen the default read rule for other workflows.

## 2026-12-26 - vacua-site commit step ran git commit without identity set in that step (K-124) - vacua-site

Seen: 2026-12-26.

Symptom: P45 (K-37) flagged `KingVacua/vacua-site/.github/workflows/fix-library-sync.yml:77`: "runs git commit/rebase without full git identity" on the `Compare and update the copy` step, which ran `git commit` while the identity was set only in an earlier step.

Status: closed.

Cause (K-124): the workflow set `git config user.name` and `git config user.email` in an earlier step ("Prepare the sync branch") but ran `git commit` in a later step ("Compare and update the copy"). P45 checks each step on its own, so the commit step had no identity in its own text and no workflow, job or step env identity, and failed. This is the cross-step form of K-37: setting identity in an earlier step does not carry into a later step for P45's per-step check.

Evidence: vacua-site PR #174 added fix-library-sync.yml with identity in the prepare step; pre-push-audit run 52001167360 step 38 reported 1 P45 finding on vacua-site line 77; vacua-site PR #176 (site main 2634e030) moved `git config user.name` and `git config user.email` into the same step before `git commit`, taking the guard from 1 finding to 0 across all four main runs.

Fixed by: vacua-site PR #176 sets `git config user.name` and `git config user.email` inside the commit step, immediately before `git commit`; P45 passes (0 findings) on the site.

Did not work: setting identity only in the earlier "Prepare the sync branch" step; relying on it to carry into the later commit step.

Guard: P45

Prevention (K-124): if a step runs `git commit`, `git rebase` or `git pull --rebase`, set the identity in that same step (via `git config user.name` and `git config user.email` before the command, or the four `GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL`, `GIT_COMMITTER_NAME` and `GIT_COMMITTER_EMAIL` env keys in workflow, job or step env); never set it only in an earlier step. Run `python3 scripts/check_workflow_git.py <repo-root> --repo-name KingVacua/<repo>` after an identity change.

## 2026-12-27 - GitHub installation rate limit failed jobs that were fine (K-125) - pre-push-audit

Seen: 2026-12-27.

Symptom: PR #284 checks failed with HTTP 403 `API rate limit exceeded for installation` while the change was correct.

Status: closed.

Cause (K-125): the GitHub App installation that runs the workflow and its API calls hit the GitHub API installation rate limit. Jobs that call the API failed with `API rate limit exceeded for installation`. The diff was not the cause, and no code change could fix it.

Evidence: PR #284 head `2c4783453db23dc1a2fc106f52d889848caef91f`: workflow checker run 52072615388 jobs 161010664923 and 161010664670 and CodeQL run 52072611335 jobs 161010657621 and 161010657202 all showed HTTP 403 `API rate limit exceeded for installation`; pre-push audit run 52072615333 audit job 161010663976 and self-check template run 52072615365 job 161010664115 passed on the same head.

Fixed by: retry the failed jobs on the same head after the installation rate limit clears; no code change, no weakened check, and no secret or token change. `scripts/quota_failure.py` already marks rate-limit-only failed logs as quota so live-break and repeat reports do not call them a code break.

Did not work: changing code or weakening checks to get past the rate limit; the jobs failed on the GitHub API before reading the change.

Guard: manual - the branch owner checks the failed job log for an installation rate limit and reruns only the failed jobs; `scripts/quota_failure.py` keeps quota failures out of live-break and repeat reports.

Prevention (K-125): when a job fails with an installation rate limit (HTTP 403 `API rate limit exceeded for installation`, or a secondary rate limit), retry the failed job; never "fix" it by changing code, weakening a check, or changing secrets or tokens. CI must not treat that failure as a code break.


## 2026-12-27 - unpinned pip requirement can change between runs (K-126) - pre-push-audit

Seen: 2026-12-27

Symptom: a job installs a package from a version range and later installs a different release, so the same commit can pass one day and fail the next with no repository change.

Cause (K-126): a workflow ran `pip install` with a requirement that had no `==` pin, so pip chose the newest release that fit the range or no range. A new upstream release can then break install or tests without any change in the repository. This is the backfill entry for prevention rule P3; no separate live incident was recorded for it.

Evidence: README rule P3 (`scripts/check_workflows.py`); `check_p3` in `scripts/check_workflows.py` reads every workflow `pip install` step and reports each requirement line that lacks `==`.

Fixed by: `scripts/check_workflows.py` now enforces P3 in the workflow checker and in `scripts/check_all.py`, so an unpinned pip requirement fails the check before it reaches main.

Did not work: leaving the requirement unpinned and relying on a warm pip cache, an earlier job, or a separate lock file did not stop the installed version from changing.

Guard: P3

Prevention (K-126): pin every pip requirement in a workflow `pip install` command with `==`, for example `package==1.2.3`, and run `python3 scripts/check_workflows.py <repo-root> --repo-name KingVacua/<repo>` after a requirement change.

Status: closed.

## 2026-12-27 - workflow script is not executable in git (K-127) - pre-push-audit

Seen: 2026-12-27

Symptom: a workflow step that runs `bash script.sh` or `./script.sh` fails with `Permission denied` or `cannot execute` even though the script exists on disk.

Cause (K-127): a shell script that a workflow runs was committed with mode `100644` instead of `100755`. The checkout writes the file without the execute bit, so the runner cannot run it. This is the backfill entry for prevention rule P4; no separate live incident was recorded for it.

Evidence: README rule P4 (`scripts/check_workflows.py`); `check_p4` in `scripts/check_workflows.py` reads the git mode of every shell script a workflow runs and reports any mode other than `100755`.

Fixed by: `scripts/check_workflows.py` enforces P4 in the workflow checker and in `scripts/check_all.py`; a script with the wrong git mode fails the check.

Did not work: running `chmod +x` in a later workflow step hid the problem only for that run and left the committed mode wrong for other jobs and clones.

Guard: P4

Prevention (K-127): make every shell script that a workflow runs mode `100755` in git (`git update-index --chmod=+x <script>` and commit it), and run `python3 scripts/check_workflows.py <repo-root> --repo-name KingVacua/<repo>` after adding a script.

Status: closed.

## 2026-12-27 - later step reads a step that can be skipped (K-128) - pre-push-audit

Seen: 2026-12-27

Symptom: a later step runs after an earlier step with an `if:` was skipped or failed, reads `steps.<id>.outputs` or `steps.<id>.outcome`, gets an empty value and fails with a missing artifact or a wrong branch.

Cause (K-128): a later step used the result of an earlier step that had an `if:` guard, and the later step had no guard of its own. The earlier step can be skipped, so its outputs are empty and the later step runs on whatever empty value remains. This is the backfill entry for prevention rule P5; no separate live incident was recorded for it.

Evidence: README rule P5 (`scripts/check_workflows.py`); `check_p5` in `scripts/check_workflows.py` reports a later step that reads `steps.<id>.` when the step with that id has an `if:` and the later step does not test `steps.<id>.outcome` or `always()`.

Fixed by: `scripts/check_workflows.py` enforces P5 in the workflow checker and in `scripts/check_all.py`; duplicate step ids and unguarded reads fail the check.

Did not work: assuming the earlier step always runs because it sits earlier in the job did not stop the skip, and adding `continue-on-error` widened the empty-result path.

Guard: P5

Prevention (K-128): when a later step reads a step that has an `if:`, give the later step a guard such as `if: always() && steps.<id>.outcome == 'success'` or fail plainly when the result is empty; never rely on step order alone.

Status: closed.

## 2026-12-27 - test job runs where its package is not importable (K-129) - pre-push-audit

Seen: 2026-12-27

Symptom: a test job fails at import time with `ModuleNotFoundError` or `ImportError`, or runs zero tests because the package under test is not on the import path from the job's working directory.

Cause (K-129): a test job ran tests from a directory where the package could not be imported, or without installing the package or setting the working directory that the tests need. This is the backfill entry for prevention rule P6; no separate live incident was recorded for it.

Evidence: README rule P6 (`scripts/check_workflows.py`); `check_p6` in `scripts/check_workflows.py` checks test jobs against the package locations in the checkout and reports a job that runs where the package is not importable.

Fixed by: `scripts/check_workflows.py` enforces P6 in the workflow checker and in `scripts/check_all.py`.

Did not work: adding ad-hoc `sys.path` edits or a fallback test runner inside the test job hid the setup gap instead of fixing the job's working directory or install step.

Guard: P6

Prevention (K-129): run a test job from the directory where its package is importable, or install the package first, and run `python3 scripts/check_workflows.py <repo-root> --repo-name KingVacua/<repo>` after changing a test job.

Status: closed.

## 2026-12-27 - paths filter does not include the tests it gates (K-130) - pre-push-audit

Seen: 2026-12-27

Symptom: a change to tested code starts the workflow, or a change to the tests starts nothing, so the test job is skipped while the files it covers change.

Cause (K-130): a workflow `paths:` filter listed the source paths but not the test files that the workflow runs. A pull request that changes only a test file starts no job, and a path outside the list can skip the test gate. This is the backfill entry for prevention rule P7; no separate live incident was recorded for it.

Evidence: README rule P7 (`scripts/check_workflows.py`); `check_p7` in `scripts/check_workflows.py` compares the workflow's test targets with its `paths:` patterns and reports a missing test path.

Fixed by: `scripts/check_workflows.py` enforces P7 in the workflow checker and in `scripts/check_all.py`.

Did not work: adding only the top-level tests folder to one trigger or relying on the branch protection rule did not cover the test files that the job actually runs.

Guard: P7

Prevention (K-130): include the test files a workflow runs in every `push` and `pull_request` `paths:` filter that gates it, or remove the filter; run `python3 scripts/check_workflows.py <repo-root> --repo-name KingVacua/<repo>` after editing `paths:`.

Status: closed.

## 2026-12-27 - empty token passes a guarded step (K-131) - pre-push-audit

Seen: 2026-12-27

Symptom: a step that needs a token runs with an empty secret, makes an unauthenticated or empty-token call, and either reports a misleading error or passes as if the work was done.

Cause (K-131): a step that reads a secret had no empty-value failure: the check exited 0 on an empty token or the step set `continue-on-error: true` while it needed the secret. This is the backfill entry for prevention rule P8; no separate live incident was recorded for it.

Evidence: README rule P8 (`scripts/check_workflows.py`); `check_p8` in `scripts/check_workflows.py` reports a step that continues on error while it needs a secret or that exits 0 when the secret value is empty.

Fixed by: `scripts/check_workflows.py` enforces P8 in the workflow checker and in `scripts/check_all.py`.

Did not work: printing a warning and continuing, or exiting 0 on an empty token, hid the missing credential and let the job look green.

Guard: P8

Prevention (K-131): when a step needs a token, fail with a non-zero exit when the token is empty, do not set `continue-on-error: true` on that step, name the missing secret in the message, and run `python3 scripts/check_workflows.py <repo-root> --repo-name KingVacua/<repo>` after changing a token step.

Status: closed.

## 2026-12-27 - workflow has no permissions block (K-132) - pre-push-audit

Seen: 2026-12-27

Symptom: a workflow runs with the repository default token scope instead of the narrow read scope it needs, so a compromised step or a changed repository setting can give the job write access it never asked for.

Cause (K-132): the workflow had no top-level `permissions:` block and one or more jobs had no job-level block, so those jobs inherited the repository default token permissions. This is the backfill entry for prevention rule P11; no separate live incident was recorded for it.

Evidence: README rule P11 (`scripts/hardening_rules.py`); `check_p11` in `scripts/hardening_rules.py` reports a workflow that has no `permissions:` block and at least one job without its own block.

Fixed by: `scripts/hardening_rules.py` enforces P11 in the workflow checker and in `scripts/check_all.py`.

Did not work: relying on the repository's default token setting, or setting permissions only in one job, did not cover the other jobs in the workflow.

Guard: P11

Prevention (K-132): give every workflow an explicit `permissions:` block at the top or on every job, starting from `permissions: {contents: read}` and adding only the scopes a job needs; run `python3 scripts/hardening_rules.py <repo-root> --repo-name KingVacua/<repo>` after changing permissions.

Status: closed.

## 2026-12-27 - job has no timeout-minutes (K-133) - pre-push-audit

Seen: 2026-12-27

Symptom: a hung step can hold a runner for hours because the job has no shorter time limit than GitHub's default.

Cause (K-133): housekeeping rule with no recorded live failure. No job was recorded hanging until the default 360-minute limit; the rule exists to keep every job bounded. The cause it prevents is a job with no `timeout-minutes`, or a reusable-workflow call that sets `timeout-minutes` where GitHub rejects it. This is the backfill entry for prevention rule P12.

Evidence: README rule P12 (`scripts/hardening_rules.py`); `check_p12` in `scripts/hardening_rules.py` reports a job with no `timeout-minutes` and a `uses:` reusable-workflow job that also sets one.

Fixed by: `scripts/hardening_rules.py` enforces P12 in the workflow checker and in `scripts/check_all.py`.

Did not work: setting a timeout only on the long step or only in one job left the other jobs unbounded.

Guard: P12

Prevention (K-133): set `timeout-minutes` on every job, except a job that calls a reusable workflow with `uses:` at job level (set the timeout in the called workflow instead), and run `python3 scripts/hardening_rules.py <repo-root> --repo-name KingVacua/<repo>` after changing a job.

Status: closed.

## 2026-12-27 - checkout keeps the token in a job that does not push (K-134) - pre-push-audit

Seen: 2026-12-27

Symptom: a read-only job leaves the checkout token in `.git/config`, where a later step in the same job can read and use it to write.

Cause (K-134): a checkout step in a job that never runs `git push` did not set `with: persist-credentials: false`, so the action stored the token in the local git config. This is the backfill entry for prevention rule P14; no separate live incident was recorded for it.

Evidence: README rule P14 (`scripts/hardening_rules.py`); `check_p14` in `scripts/hardening_rules.py` reports a checkout in a job that has no `git push` and does not set `persist-credentials: false`.

Fixed by: `scripts/hardening_rules.py` enforces P14 in the workflow checker and in `scripts/check_all.py`.

Did not work: removing the token in one later step did not cover a different step or a failure before that cleanup step.

Guard: P14

Prevention (K-134): in every job that never pushes, give each checkout step `with: persist-credentials: false`; run `python3 scripts/hardening_rules.py <repo-root> --repo-name KingVacua/<repo>` after changing a checkout step.

Status: closed.

## 2026-12-27 - secret on the command line or echoed in a step (K-135) - pre-push-audit

Seen: 2026-12-27

Symptom: a secret value appears in the workflow command line or in the step log, so it can leak to logs or to any process that can read the process list.

Cause (K-135): a step put `${{ secrets.NAME }}` directly into its `run:` command text or passed a secret through a command-line option, or printed it with echo. A secret must come from an `env:` key instead and must never be echoed. This is the backfill entry for prevention rule P15; no separate live incident was recorded for it.

Evidence: README rule P15 (`scripts/hardening_rules.py`); `check_p15` in `scripts/hardening_rules.py` reports inline `secrets.` expressions in command text, secrets on command-line options and steps that echo a secret.

Fixed by: `scripts/hardening_rules.py` enforces P15 in the workflow checker and in `scripts/check_all.py`.

Did not work: masking the value with a log command, or passing the secret as an ordinary environment variable only in one step, did not remove the inline or echoed copy.

Guard: P15

Prevention (K-135): put each secret in an `env:` key and read it as `$NAME` in the step, never put `${{ secrets.NAME }}` directly in `run:` text or a command-line flag, and never echo it; run `python3 scripts/hardening_rules.py <repo-root> --repo-name KingVacua/<repo>` after changing a secret step.

Status: closed.

## 2026-12-27 - secret guard does not name the missing secret (K-136) - pre-push-audit

Seen: 2026-12-27

Symptom: a step stops because a secret is missing, but its failure text does not say which secret is missing, so the owner has to read the workflow to find out.

Cause (K-136): a step guarded on a secret failed without naming that secret in its failure message. This is the backfill entry for prevention rule P16; no separate live incident was recorded for it.

Evidence: README rule P16 (`scripts/hardening_rules.py`); `check_p16` in `scripts/hardening_rules.py` reports a step that guards on a secret but whose failure text does not name that secret.

Fixed by: `scripts/hardening_rules.py` enforces P16 in the workflow checker and in `scripts/check_all.py`.

Did not work: printing a generic "missing token" line did not tell the owner which repository secret to add.

Guard: P16

Prevention (K-136): when a step checks that a secret is present, print the secret name in the failure message and exit non-zero; run `python3 scripts/hardening_rules.py <repo-root> --repo-name KingVacua/<repo>` after changing the guard.

Status: closed.

## 2026-12-27 - two scheduled workflows start on the same minute (K-137) - pre-push-audit

Seen: 2026-12-27

Symptom: two scheduled workflows in one repository start at the same minute, so their jobs compete for runners and make the schedule report harder to read.

Cause (K-137): housekeeping rule with no recorded live failure. No failure was recorded from a minute clash; the rule keeps scheduled starts in one repository apart so they do not pile up on the same runner moment. This is the backfill entry for prevention rule P17.

Evidence: README rule P17 (`scripts/hardening_rules.py`); `check_p17` in `scripts/hardening_rules.py` compares the cron minutes of every scheduled workflow in one repository and reports two workflows that start on the same minute.

Fixed by: `scripts/hardening_rules.py` enforces P17 in the workflow checker and in `scripts/check_all.py`.

Did not work: moving one schedule by a few minutes without checking the other crons in the repository could create a new clash.

Guard: P17

Prevention (K-137): give each scheduled workflow in a repository its own start minute, check the ecosystem schedule map with `python3 scripts/schedule_map.py` before adding a schedule, and run `python3 scripts/hardening_rules.py <repo-root> --repo-name KingVacua/<repo>`.

Status: closed.

## 2026-12-27 - scheduled repository has no keepalive (K-138) - pre-push-audit

Seen: 2026-12-27

Symptom: GitHub switches off a scheduled workflow after 60 days without repository activity, so the schedule stops running with no error.

Cause (K-138): a repository used a `schedule:` trigger but had no `.github/keepalive.md` file, no scheduled job that commits, and no step or workflow text that writes a keepalive file. GitHub disables an inactive schedule after 60 days. This is the backfill entry for prevention rule P18; no separate live incident was recorded for it.

Evidence: README rule P18 (`scripts/hardening_rules.py`); `check_p18` in `scripts/hardening_rules.py` reports a repository with a scheduled workflow and no keepalive file, committing scheduled job or keepalive step.

Fixed by: `scripts/hardening_rules.py` enforces P18 in the workflow checker and in `scripts/check_all.py`.

Did not work: relying on the workflow history page to notice the stop after 60 days did not prevent it, and a manual run did not keep the schedule enabled.

Guard: P18

Prevention (K-138): in a repository that depends on a schedule, keep a monthly job that appends to `.github/keepalive.md` or let a scheduled job commit, and run `python3 scripts/hardening_rules.py <repo-root> --repo-name KingVacua/<repo>` after changing schedules.

Status: closed.

## 2026-12-27 - pinned action SHA has no release comment (K-139) - pre-push-audit

Seen: 2026-12-27

Symptom: an action is pinned to a full commit SHA, but a reader cannot tell which release that SHA belongs to.

Cause (K-139): housekeeping rule with no recorded live failure. No failure was recorded from a missing release comment; the rule keeps each SHA pin readable so a pin update can be checked against the release it names. This is the backfill entry for prevention rule P19.

Evidence: README rule P19 (`scripts/hardening_rules.py`); `check_p19` in `scripts/hardening_rules.py` reports an action `uses:` pinned to a 40-character SHA without a `# v<version>` comment.

Fixed by: `scripts/hardening_rules.py` enforces P19 in the workflow checker and in `scripts/check_all.py`.

Did not work: writing the release only in a separate document, or only on one pin, did not make each pin line readable on its own.

Guard: P19

Prevention (K-139): write `# v<version>` after every action pin that uses a 40-character SHA, for example `uses: owner/action@<sha>  # v4.2.2`, and run `python3 scripts/hardening_rules.py <repo-root> --repo-name KingVacua/<repo>` after updating a pin.

Status: closed.

## 2026-12-27 - test class or function is not collected by the runner (K-140) - pre-push-audit

Seen: 2026-12-27

Symptom: a test class or test function exists in the repository, runs nowhere, prints no error, and the suite stays green without running it.

Cause (K-140): a class that holds `test*` methods did not start with `Test` and did not subclass `unittest.TestCase`, or a test function sat in a file whose name is not `test_*.py` or `*_test.py`. The runner silently skips it. This is the backfill entry for prevention rule P20; no separate live incident was recorded for it.

Evidence: README rule P20 (`scripts/collect_rules.py`); `check_p20` in `scripts/collect_rules.py` reports a class or test function the runner will not collect, and `tests/test_collect_rules.py` covers it.

Fixed by: `scripts/collect_rules.py` enforces P20 in the workflow checker and in `scripts/check_all.py`.

Did not work: trusting a green suite count or adding the class to only one runner configuration did not make the runner collect it.

Guard: P20

Prevention (K-140): give every test class a name that starts with `Test` or subclass `unittest.TestCase`, put every test function in a `test_*.py` or `*_test.py` file, and run `python3 scripts/collect_rules.py <repo-root> --repo-name KingVacua/<repo>` after adding tests.

Status: closed.

## 2026-12-27 - root ci-audit.yml action pins drift from the canonical workflows (K-141) - pre-push-audit

Seen: 2026-12-27

Symptom: the root `ci-audit.yml` template still points at an old action commit after Dependabot updates the actions in `.github/workflows`, so a workflow copied from the template uses a stale pin or a pin that no canonical workflow uses.

Cause (K-141): the root `ci-audit.yml` is a copy-and-go template. Dependabot updates actions in `.github/workflows`, but it does not update this root template, so its action pins can go stale. A pin can also be a moving tag instead of a full 40-character SHA, or name an action no canonical workflow pins. This is the cause recorded from `scripts/check_ci_audit_drift.py` itself; no separate live run was recorded, and the drift is caught by the P23 check.

Evidence: README rule P23 and the guard script `scripts/check_ci_audit_drift.py` (its docstring says the root template can go stale because Dependabot does not update it); `tests/test_check_ci_audit_drift.py` covers the pin drift, moving pin, missing workflow and check-error paths. `.github/workflows/check-workflows.yml` runs P23 every workflow checker pass and fails the run when the script or the check itself cannot run.

Fixed by: `scripts/check_ci_audit_drift.py` compares every action pin in the root `ci-audit.yml` with the pins for the same action in `.github/workflows/*.yml` and fails on a moving pin, a stale pin, an action no workflow pins, a missing workflow or a check error. P23 is wired into the nightly workflow checker and `scripts/pr_preflight.py`.

Did not work: relying on Dependabot to update the root template, or skipping the root check when the template cannot be read, let the stale pin pass. The whole guard is automated; no manual step remains.

Guard: P23

Prevention (K-141): after every action update, update the root `ci-audit.yml` pin to the same full 40-character SHA as the canonical workflow and run `python3 scripts/check_ci_audit_drift.py <repo-root> --repo-name KingVacua/<repo>`; the P23 check runs in the workflow checker and fails the run when it cannot run.

Status: closed.

## 2026-12-27 - privileged writer workflow could run outside its owner-only dispatch gate (K-142) - pre-push-audit

Seen: 2026-12-27

Symptom: a VacuaInterval workflow that writes with an environment secret, a branch write or a GitHub API update to `main` can run on a push, pull request or schedule instead of only by hand, or sits in a registry tier that is not owner-only, or carries no plain review note of what it writes and which token it uses.

Cause (K-142): a privileged writer path was not limited to `workflow_dispatch`, or its registry tier or review note did not match the write it performs. K-32 recorded the same class of gap when new VacuaInterval workflows landed without registry cards or reviewed-writer entries; P48 now checks the privileged write path directly. This is the backfill entry for the P48 guard; no separate new live incident was recorded for it.

Evidence: README rule P48 (`scripts/check_privileged_writers.py`); the script's docstring lists the three checks (dispatch-only privileged path, `owner-only` tier, plain review note naming the write and token) and `tests/test_privileged_writers.py` covers them. K-32 records the earlier VacuaInterval failure that P47 and P48 guard.

Fixed by: `scripts/check_privileged_writers.py` enforces P48 in the workflow checker and in `scripts/check_all.py`; findings include the declared permissions block as evidence and name the file, line, workflow and K-32.

Did not work: relying on the registry card alone, or keeping a read-only job on `push` without a dispatch condition on every privileged write job, did not satisfy P48.

Guard: P48

Prevention (K-142): run every privileged write job only on `workflow_dispatch`, use the `owner-only` tier, write a plain review note naming what it writes and which token or secret it uses, and run `python3 scripts/check_privileged_writers.py <repo-root> --repo-name KingVacua/VacuaInterval` after changing such a workflow.

Status: closed.

## 2026-12-27 - one job runs the same command twice (K-143) - pre-push-audit

Seen: 2026-12-27

Symptom: a job repeats the same script with the same arguments, the same test or checker command or the same step command twice, wastes job time and can hit the job timeout or repeat a side effect.

Cause (K-143): one job ran the same build or check command twice. K-71 recorded this shape for the book checks job, which hit its 10-minute limit from the duplicate command; P55 now checks the repeated command shape directly. This is the backfill entry for prevention rule P55.

Evidence: README rules P55 (`scripts/check_workflow_shape.py`) and K-71; `check_workflow_shape.py` reports a job that runs the same script with the same arguments, the same test or checker command or the same step command twice, and `tests/test_workflow_shape.py` covers the bad and good cases. K-71 records the duplicate-command incident and the 10-minute limit.

Fixed by: `scripts/check_workflow_shape.py` enforces P55 in the workflow checker and in `scripts/check_all.py`; multi-mode calls with different arguments, distinct scripts, heredoc bodies, shell control lines, mutually exclusive `if:` steps and literal `if: false` steps pass.

Did not work: copying the same command into two steps with different names, or relying on the job timeout to stop it, did not remove the duplicate work.

Guard: P55

Prevention (K-143): run each script, test command or step command once per job; use different arguments, separate jobs or mutually exclusive `if:` steps for multi-mode runs, and run `python3 scripts/check_workflow_shape.py <repo-root> --repo-name KingVacua/<repo>` after editing a job's steps.

Status: closed.

## 2026-12-27 - shared-path copy differs from canonical or is not in the table (K-144) - pre-push-audit

Seen: 2026-12-27

Symptom: a contract repository holds a copy of a shared file at a path in `config/shared-files.json` that differs from the canonical copy, or holds an existing copy at a shared path that the table does not list for it, and the drift goes unseen because P57 checks only listed repositories.

Cause (K-144): P57 compares copies only for repositories listed under each shared-file entry. A contract repository that carries a file at a shared path but is not listed under that entry, or whose copy differs from the canonical `KingVacua/pre-push-audit` main copy (or rendered self-check template), can drift with no finding. This is the backfill entry for prevention rule P65; no separate live incident was recorded for it.

Evidence: README rule P65 (`scripts/check_shared_drift.py`); `tests/test_shared_drift_p65.py` covers matching copies, byte drift, unlisted copies and missing clones; `.github/workflows/pre-push-audit.yml` runs P65 every Wednesday at 10:33 UTC and by hand on fresh clones of all 18 contract repositories.

Fixed by: `scripts/check_shared_drift.py --clones DIR --p65` checks every contract repository that has a file at every table path, fails with repository, path and byte difference on drift or an unlisted copy, and fails plainly when a clone or table cannot be read.

Did not work: adding only the one drifted repository to its table entry, or editing another repository from this checker, did not cover the other unlisted copies and would hide the shared-file contract.

Guard: P65

Prevention (K-144): for every path in canonical `config/shared-files.json`, keep every contract repository's copy byte-identical to canonical `KingVacua/pre-push-audit` main (or rendered from the canonical self-check template), list every repository that carries the file in that entry, never auto-edit another repository from this check, and sync through a PR after `python3 scripts/check_all.py <repo> --repo-name KingVacua/<name> --skip-p26` passes; run `P65` weekly and before merging a shared-file change.

Status: closed.

## 2026-12-27 - weapon forging server is the likely cause of a later forge failure (K-145) - VacuaInterval-RiftWardens

Seen: 2026-12-27

Symptom: a later Godot or audit job fails while loading weapon data, rolling a forged weapon, checking the gun rule, or checking weapon-smithing skill gain, and the failure traces to the server-side weapon forging piece that landed today.

Cause (K-145): the server-side weapon forging and gun rule piece landed on `VacuaInterval-RiftWardens` main in PR #128. It added `game/world/weapons.json` and `game/server/world_weapons.gd` with 90,720,000 forgeable builds, three parts, three materials, heat, quench, maker marks, forge quality, hardening, three forge designs, the gun rule, wear, repair, enhance and weapon-smithing skill gain. No failure was recorded when the piece landed. This entry points a later failure in that area at the PR and the evidence run.

Evidence: PR #128 (`Add server-side weapon forging and gun rule`), head a5e1ccb34ee48c7371b3963e86dc212a784a1f6e, merge 98e38434e8263655e42f150d625bae6c425871f9; PR workflow runs 52073193666 (`audit`), 52073193625 (`render3d`) and 52073193662 (`godot`) all completed success. Main push runs 52074210176 (`godot`), 52074210067 (`audit`) and 52074210135 (`render3d`) all completed success.

Fixed by: no repair was needed at landing; PR #128 merged with every job green. Read the failing forge or world check output first and compare it with PR #128 before changing any other game system.

Did not work: guessing from an older weapon or skill failure did not identify the forge piece, and a red rerun without checking the forge log did not separate a regression from a flake.

Guard: manual - a later Godot check failure in weapon forging points to PR #128; read the forge check log first.

Prevention (K-145): when a weapon forging check fails after this piece, read the forge, world and contract logs first, confirm whether the failure names `game/world/weapons.json` or `game/server/world_weapons.gd`, and run the same check locally before you edit an unrelated system.

Status: closed.

## 2026-12-27 - forge station and weapon panel is the likely cause of a later forge UI failure (K-146) - VacuaInterval-RiftWardens

Seen: 2026-12-27

Symptom: a later Godot or render job fails while opening the town forge station, loading the forge, weapons, enhance or harden panel, checking the gun law refusal, or comparing the four 3d-forge screenshots.

Cause (K-146): the town forge station and weapon panel landed on `VacuaInterval-RiftWardens` main in PR #129. It added the hearth, anvil and quench barrel station from palette shapes, opened the forge view from the use prompt, and added the forge, weapons, enhance and harden panel with plain stat words, trait lists, cost and risk lines, gun law refusal, no guns in shops or forge designs, eight 3d-forge screenshots under `docs/screenshots/3d` and headless panel and world checks. No failure was recorded when the piece landed.

Evidence: PR #129 (`Add the town forge station and weapon panel`), head bb4a8c951c69b91ace6ce314209b6be2a961bbf6, merge 057cda491809d29578610ae901131f08eed469b5; PR workflow runs 52080234391 (`audit`), 52080234418 (`render3d`) and 52080234419 (`godot`) all completed success. Main push runs 52081381585 (`render3d`), 52081373223 (`godot`) and 52081372991 (`audit`) all completed success.

Fixed by: no repair was needed at landing; PR #129 merged with every job green. Read the panel or screenshot check output first and compare it with PR #129.

Did not work: assuming a panel failure is a server forge failure did not separate the station and panel piece from the server piece in K-145.

Guard: manual - a later Godot check failure in the forge station or weapon panel points to PR #129; read the panel check log first.

Prevention (K-146): when a forge station, weapon panel, gun refusal or 3d-forge screenshot check fails, read the panel log first, confirm whether the failure names the forge panel or station files, and compare the screenshot or panel output with PR #129 before you edit the server forge rules.

Status: closed.

## 2026-12-27 - pet house and pets is the likely cause of a later pet failure (K-147) - VacuaInterval-RiftWardens

Seen: 2026-12-27

Symptom: a later Godot, render or audit job fails while loading the pet house outside town, checking loyalty or bond over time, taming or capturing a stray, opening the pet panel, or saving a pet with a character.

Cause (K-147): the pets piece landed on `VacuaInterval-RiftWardens` main in PR #130. It added `game/world/pets.json`, `game/server/world_pets.gd`, the pet house outside town on the wild map, pet records with owner, loyalty, bond and state, stray timers, tame steps, capture rolls, catching another player's stray with a journal line for the old owner, six intelligence ranks, the pet panel with My Pets, Tame, Capture and Catch Stray tabs, and pet checks in the pet, panel, world and 3D suites. No failure was recorded when the piece landed.

Evidence: PR #130 (`Add the pet house, pets, tame, capture and pet panel`), head d474bdebb9280c2217dc2cc58f41ab74a409d979, merge c4152405feaddbf8800cf3ea50ad8ae92dc88f4f; PR workflow runs 52087804079 (`audit`), 52087804003 (`render3d`) and 52087804000 (`godot`) all completed success. Main push runs 52088859225 (`audit`), 52088859166 (`godot`) and 52088859154 (`render3d`) all completed success.

Fixed by: no repair was needed at landing; PR #130 merged with every job green. Read the pet, pet panel or world check output first and compare it with PR #130.

Did not work: treating a pet panel failure as a panel-only bug did not check the server pet record, stray timer or save path added in the same PR.

Guard: manual - a later Godot check failure in pets, the pet house or the pet panel points to PR #130; read the pet check log first.

Prevention (K-147): when a pet check fails, read the pet, pet panel, world or 3D check log first, confirm whether the failure names `game/world/pets.json`, `game/server/world_pets.gd` or the pet panel, and compare the failing case with PR #130 before you edit another system.

Status: closed.

## 2026-12-27 - hidden magic ways and spells is the likely cause of a later magic failure (K-148) - VacuaInterval-RiftWardens

Seen: 2026-12-27

Symptom: a later Godot, render or audit job fails while checking a hidden way into magic, a study roll, a rank-gated spell, the magic panel, a 3D magic site, or the magic playthrough check.

Cause (K-148): the magic piece landed on `VacuaInterval-RiftWardens` main in PR #131. It added `game/world/magic.json` with three hidden ways in, the hidden mark on the shore, the wood teacher and the wild old text, `game/server/world_magic.gd` with hour, price and risk checks, study rolls, failed lessons, practice steps, rank proof gates and four spells (lock, light, wound and sound), the magic panel opened at a hidden way, 3D sites and active effect shapes, no trainer in town and no magic menu, and `game/tests/magic_playthrough_check.gd` with panel, world and 3D checks. No failure was recorded when the piece landed.

Evidence: PR #131 (`Add hidden magic ways, four rank-gated spells and the magic panel`), head d93c86b8a16f8fcfc65f82b915dfa65e746f5e24, merge a2f381a14c1d45c55d63ca7b80df718458d7edd0; PR workflow runs 52096797371 (`audit`), 52096797316 (`render3d`) and 52096797362 (`godot`) all completed success. Main push runs 52097771520 (`render3d`), 52097771542 (`godot`) and 52097771543 (`audit`) all completed success.

Fixed by: no repair was needed at landing; PR #131 merged with every job green. Read the magic playthrough, panel or world check output first and compare it with PR #131.

Did not work: checking only the magic panel did not cover the hidden ways, study rolls, rank proof gates, spell prices or cooldowns added on the server.

Guard: manual - a later Godot check failure in hidden magic ways, spells or the magic panel points to PR #131; read the magic check log first.

Prevention (K-148): when a magic check fails, read the magic playthrough, panel, world or 3D check log first, confirm whether the failure names `game/world/magic.json`, `game/server/world_magic.gd`, the magic panel or `game/tests/magic_playthrough_check.gd`, and compare the failing case with PR #131.

Status: closed.

## 2026-12-27 - skill tiers and strong enemy profile is the likely cause of a later fight failure (K-149) - VacuaInterval-RiftWardens

Seen: 2026-12-27

Symptom: a later Godot, render or audit job fails while checking a skill tier, proof in play, practice gain falloff, tier progress in the skills panel, attack growth, or one of the basic, mastery or careless-mastery fight outcomes against the strong enemy profile.

Cause (K-149): skill tiers with attack growth landed on `VacuaInterval-RiftWardens` main in PR #132. It added `game/rpg/skill_tiers.json` with five named skill tiers for every skill, server-owned proof in play, small practice gain with falloff, tier progress in the skills panel, attack growth and a strong enemy profile, plus headless checks for the three fight outcomes: basic loses, mastery with good reads wins, careless mastery loses. The forge, pets, shore and magic pieces were untouched. No failure was recorded when the piece landed.

Evidence: PR #132 (`Add skill tiers with proof in play and strong enemy balance`), head 66a2c065ed595da36bd891030e89f811d25fc51a, merge d4ad13a0bd7fe3c38473b836c8e320fd58e202c1; PR workflow runs 52107421187 (`audit`), 52107421142 (`render3d`) and 52107421150 (`godot`) all completed success. Main push runs 52108575401 (`audit`), 52108575354 (`render3d`) and 52108575413 (`godot`) completed success on attempt 2; attempt 1 failed in the headless load check, recorded as the flake in K-150.

Fixed by: no repair was needed for the skill tier code; PR #132 merged with every job green. The attempt 1 `godot` failure was the separate load-check flake in K-150. Read the skill tier, fight or panel check output first and compare it with PR #132.

Did not work: treating the attempt 1 `godot` failure as a skill tier regression did not match the log; the same run id passed on rerun with no code change, so the red job was the timing flake in K-150.

Guard: manual - a later Godot check failure in skill tiers, proof in play, attack growth or the strong enemy profile points to PR #132; read the fight or skill check log first.

Prevention (K-149): when a skill or fight check fails, read the skill tier, skills panel or fight check log first, confirm whether the failure names `game/rpg/skill_tiers.json` or the fight outcome checks, compare it with PR #132, and check whether the load check flake in K-150 also ran in the same job before you edit the tier numbers.

Status: closed.

## 2026-12-27 - godot headless load check failed on a slow runner and passed on rerun (K-150) - pre-push-audit

Seen: 2026-12-27

Symptom: the `godot` workflow job `headless` failed at the blocking step `Load check (blocking)` at 12:32:00 UTC on main d4ad13a0, and the rerun of the same run id passed with no code change.

Cause (K-150): the load check is timing based. `game/tests/load_check.gd` reads wall-clock time with `Time.get_ticks_msec()` and `Time.get_ticks_usec()` and fails when a tick or the total check time passes a fixed budget. A slow shared runner adds a scheduling pause, so a timing check turns red with no code change. This was a flake, not a product regression. The existing P58 test timing guard scanned only Python test files and did not scan GDScript test files, so it did not catch this shape.

Evidence: run 52108575413 (`godot`, push, head d4ad13a0bd7fe3c38473b836c8e320fd58e202c1) attempt 1 job 161126038767 (`headless`) failed at 12:32:00 UTC; step `Load check (blocking)` started 12:31:40 UTC and failed at 12:32:00 UTC. Attempt 2 of the same run id, job 161129601592, passed the same step from 12:40:37 UTC to 12:40:53 UTC with no code change. The other jobs in attempt 1 (`gdscript`, `fight-rules`, `world-coverage`, `headless-fight-play`, `contracts`) passed, and the workflow run finished success on attempt 2.

Fixed by: no product code change was needed; the rerun passed. The flake is recorded here as K-150. The P58 guard in `scripts/check_test_timing.py` now scans GDScript test files under `tests/` and `game/tests/` for wall-clock reads and raw sleeps, with a reviewed `# P58 allowed: <reason>` marker on the same line; `tests/test_test_timing.py` proves both the GDScript finding and the reviewed marker.

Did not work: rerunning the failed job cleared the red run but did not prevent the next slow runner from failing the same check, and changing a timing threshold without a reviewed guard did not remove dependence on wall-clock time.

Guard: P58

Prevention (K-150): a timing-based check must not fail on a slow runner alone. Use a fake or injected clock, check invariants or a marker, or put any reviewed wall-clock timing line behind `# P58 allowed: <reason>` and keep timing signal advisory. Run `python3 scripts/check_test_timing.py <repo-root> --repo-name KingVacua/<repo>` after editing a GDScript or Python test that reads the wall clock.

Status: closed.

## 2026-12-27 - workflow timing check failed only because the runner was slow (K-151) - pre-push-audit

Seen: 2026-12-27

Symptom: a workflow step or check that compares elapsed wall time with a fixed budget reports failure on a shared runner, then the same commit passes on rerun with no code change.

Cause (K-151): a timing-based workflow step treated wall-clock duration as a product assertion. A shared runner can pause between the measurement points, so the check turns red when only the runner was slow. P58 covered test files, but no rule checked inline workflow steps or checks that measure elapsed time and exit nonzero over a threshold.

Evidence: run 52108575413 (`godot`, push, head d4ad13a0bd7fe3c38473b836c8e320fd58e202c1) attempt 1 failed in job 161126038767 at step `Load check (blocking)` at 12:32:00 UTC, and attempt 2 of the same run id passed the same step from 12:40:37 UTC to 12:40:53 UTC with no code change; the flake is recorded in K-150. The P58 scan of the 17 non-excluded contract repositories on 2026-12-27 shows existing findings in five repositories, so the weekly all-repo scan reports P58 findings instead of failing the nightly workflow checker; RiftWardens is the one named exclusion in `config/test-timing-scan.json`.

Fixed by: added rule P114 in `scripts/check_timing_failure_guard.py`; it scans every workflow `run:` step and fails when a step measures elapsed wall time, compares it with a threshold, and exits nonzero, returns nonzero, raises or asserts, unless the comparison line carries a reviewed `# P114 allowed: <reason>` marker; a marker without a reason fails too. Timing logs and real non-timing failures pass. Added `tests/test_timing_failure_guard.py`, wired P114 into `scripts/check_all.py` and `.github/workflows/pre-push-audit.yml`, added `config/test-timing-scan.json` with one named exclusion for RiftWardens, and extended P58 with `--all-repos` plus the weekly all-repo scan step. Updated `README.md`, `docs/OPERATIONS.md`, `docs/SERVICE-RUNBOOK.md`, the guard-break report and the generated runbook. No other repository was edited and no existing check was weakened.

Did not work: rerunning the failed job cleared the red run but did not prevent the next slow runner from failing the same check; changing or removing the timing threshold without a reviewed guard either left the flake or hid a real regression; excluding only RiftWardens did not hide the other repositories' existing P58 findings from the report.

Guard: P114

Prevention (K-151): a new workflow step or check that is timing based must not report failure when only the runner was slow. Use a fake or injected clock, an invariant or a signal, log timing as advisory only, and keep the real product assertions separate. If a reviewed wall-clock comparison is required, put it behind `# P114 allowed: <reason>` on the same line. Run `python3 scripts/check_timing_failure_guard.py <repo-root> --repo-name KingVacua/<repo>` after adding or changing a timing-based workflow step, and run `python3 scripts/check_test_timing.py --all-repos --contract contract/contract.json` for the P58 cross-repo scan.

Status: closed.

## 2026-12-28 - organizer report flagged AGENTS.md as an unclear top-level file (K-152) - pre-push-audit

Seen: 2026-12-28

Symptom: the daily Repository Organizer report lists `top-level files with no clear place: AGENTS.md` for both live repositories, KingVacua/pre-push-audit and KingVacua/db-hygiene-audit, even though AGENTS.md is an instruction file both repositories are required to carry.

Cause (K-152): the shared organizer rule `unclear_top_level` in `scripts/organizer_core.py` had an allow list for docs and config files (README, LICENSE, CHANGELOG, package.json and similar), but it did not allow AGENTS.md. The organizer runs from KingVacua/pre-push-audit and reads both repositories through the same core, so the same missing entry flagged AGENTS.md in both audit reports.

Evidence: reports/organizer/2026-12-25.md, reports/organizer/2026-12-26.md and reports/organizer/2026-12-27.md each show `top-level files with no clear place: AGENTS.md` under both KingVacua/db-hygiene-audit and KingVacua/pre-push-audit. `scripts/organizer_core.py` had no `agents.md` entry in `CLEAR_TOP_LEVEL_NAMES` or its prefixes, and a direct call returned `['AGENTS.md']`.

Fixed by: added `agents.md` to `CLEAR_TOP_LEVEL_NAMES` in `scripts/organizer_core.py`, the one allow list shared by the pre-push-audit and db-hygiene-audit organizer runs, so AGENTS.md at the repository root is allowed and a subfolder AGENTS.md is not read as a top-level file; no other flag rule changed. Added three tests in `tests/test_repo_organizer_hosts.py`: a root AGENTS.md is clean, a subfolder AGENTS.md is clean, and a stray editor swap file and a credentials-like file are still flagged. Updated `docs/RUNBOOK.md` and `reports/no-automated-guard.md` from this entry.

Did not work: removing the rule or ignoring its report line would hide real problem files such as swap files and credentials-like files; copying a separate allow list into each audit repository would let one repository flag a file the other allows.

Guard: manual - tests/test_repo_organizer_hosts.py locks AGENTS.md at the root and in a subfolder as clean and keeps swap and credentials-like files flagged; no P rule covers the organizer allow list yet.

Prevention (K-152): docs and instruction files like README, CONTRIBUTING and AGENTS.md are allowed at the repository root because they tell people and agents how the repository works and are not stray files. Both audit repositories, KingVacua/pre-push-audit and KingVacua/db-hygiene-audit, use the same organizer core in `KingVacua/pre-push-audit`, so keep one allow list there and never fork it into a repository; after changing it, run `python3 -m unittest tests.test_repo_organizer tests.test_repo_organizer_hosts tests.test_repo_organizer_report` and `python3 scripts/repo_organizer.py --dry-run`.

Status: closed.

## 2026-12-28 - red runs audit exhausted the GitHub API quota before writing its report (K-153) - pre-push-audit

Seen: 2026-12-28

Symptom: the `red runs audit` workflow ran for about 38 minutes, then stopped with HTTP 403 and `remaining 0` while reading `vacua-site` runs and wrote no report.

Cause (K-153): the audit had no overall request cap and no quota-floor stop. It read `/jobs` and logs for every failed run, once for quota classification and again for evidence collection, so it burned the hourly GitHub API quota before it could finish the 18-repo report.

Evidence: dispatch run 52231242351 on main `1dca211c0b2f19b36aa7a6dd5a579ad72c0c547a` failed at 06:02 UTC with `Error: GitHub API rate limit reached (HTTP 403 on GET /repos/KingVacua/vacua-site/actions/runs/51225664553/jobs, remaining 0). Retried once and stopped. No report was written.` The earlier proof run 52224533925 had collected 1463 runs in the 7-day window, so per-run jobs calls could not fit the default token limit.

Fixed by: added `config/red-runs-budget.json` with `request_cap` and `quota_floor`, enforced by the API client and a two-phase collector in `scripts/red_runs.py`. The collector stops at the cap or when `X-RateLimit-Remaining` falls under the floor, writes the partial report, and prints `Skipped <N> runs for quota: <reason>.` It exits 0 only when at least one repo was fully checked, and exits 1 with a clear error when none was checked. `/jobs` is read only for `failure`, `timed_out` or `cancelled` runs and only once per run in a report. The honest API failure behavior from #288 and #289 stays: a failed API call with no data exits 1 and never prints `No findings.` The workflow `days` input (default 7) is passed through to the script. Added `tests/test_red_runs_budget.py`.

Did not work: retrying once after a rate limit and stopping with no report left the audit empty, and letting per-run jobs calls run without a budget exhausted the hourly quota before the report was written.

Guard: manual - `scripts/red_runs.py` enforces the request budget, jobs filter and plain quota-skip line; only a higher-limit read-only token or a shorter `days` window lets a full 7-day scan finish without quota skips.

Prevention (K-153): budget the API before collecting, take jobs only for failed runs, and report quota skips in plain words. Keep `request_cap` and `quota_floor` in `config/red-runs-budget.json`, stop before the quota is empty, write the report from what was collected, and name how many runs were skipped for quota. Keep a real API error fatal with no clean pass.

Status: closed.

## 2026-12-28 - pre-push audit blocked because Git LFS files were raw blobs and made the checkout dirty (K-154) - VacuaInterval-GraphicNovel

Seen: 2026-12-25

Symptom: GraphicNovel `pre-push audit` failed with `PUSH BLOCKED — 1 failure(s), 0 warning(s)` and `✓ tests unittest passed` after the checkout printed `Encountered 48 files that should have been pointers, but weren't:`.

Cause (K-154): the branch stored 48 `panels/issue-01/issue-01_p*-inks.png` files as raw PNG blobs even though `.gitattributes` marks `*.png` as Git LFS (`filter=lfs`). The workflow `.github/workflows/pre-push-audit.yml` uses `actions/checkout` with the default `lfs: false`; checkout warns that the files should have been pointers, and the audit's clean-tree gate sees `M panels/issue-01/...` lines in `git diff` and fails with `✗ working tree uncommitted changes present`, even though the unit tests pass. Possible causes checked: (1) raw PNG blobs committed in place of LFS pointers; (2) a build or test step modified tracked files; (3) line-ending or file-mode drift. Evidence picks (1): the checkout warning names the same 48 panel PNG paths, `.gitattributes` applies `filter=lfs` to `*.png`, tests pass, and the audit reports no other gate failure.

Evidence: push run 51749805633 and PR run 51749810868 on `c0-checks-and-issue-01` commit 59c6360890b9765ca8bd6812918d0925ed0aaa30, and push run 51749469143 and PR run 51749475010 on the same branch at ae0fe04b266c28532ef73b7605b93cbb13720d21. Logs show `Encountered 48 files that should have been pointers, but weren't:` followed by `✗ unstaged changes (git diff)`, `M panels/issue-01/issue-01_p19_inks.png` through `p48_inks.png`, `✗ working tree uncommitted changes present`, `✓ tests unittest passed`, and `PUSH BLOCKED — 1 failure(s), 0 warning(s)`.

Fixed by: `scripts/red_runs.py` matches the Git LFS pointer warning together with the dirty working-tree gate and names K-154; `tests/test_red_runs.py` has a test with the real run 51749805633 log sample. The audit gate was not weakened.

Did not work: classifying every `PUSH BLOCKED` run as K-41 gave a wrong cause when tests passed and only the working-tree gate failed.

Guard: manual - `scripts/red_runs.py` recognizes the Git LFS pointer mismatch and dirty-tree gate; only fixing the branch files makes the gate pass.

Prevention (K-154): commit LFS pointer files for files matched by `.gitattributes`, not raw binary blobs; check `git lfs ls-files` and `git status --short` after checkout and before push, and do not bypass the clean-tree gate.

Status: closed.

## 2026-12-28 - art review doc missing-panels.md is stale on the branch (K-155) - VacuaInterval-GraphicNovel

Seen: 2026-12-28

Symptom: GraphicNovel `ci.yml` `checks` failed in `Panel art checks` with `Error: docs/art-review/missing-panels.md is out of date; run python scripts/art_review.py --write` after listing missing panel images such as `- panels/issue-03: issue-03 page 6 panel 4: missing panel image for panel p24 (expected like issue-03_p24_inks.png)`.

Cause (K-155): the branch changed panel art or the missing-panel set but did not regenerate `docs/art-review/missing-panels.md`. `.github/workflows/ci.yml` runs `python scripts/art_check.py` in the `Panel art checks` step; that check compares the current panel list with the generated doc and fails when the doc is stale. Possible causes checked: (1) panel changes without regenerating the doc; (2) a change to the art review script or panel list; (3) missing LFS panel files on the runner making the list differ. Evidence picks (1): four runs on two panel branches fail at the `art_check.py` step with the exact out-of-date message; the missing-panel lines match the stale generated doc, and the runs fail after the panel art step rather than in tests or LFS setup.

Evidence: push run 52194949613 and PR run 52194956484 on `c18-panels-p04-p06` commit e5440f0ceff0eb6ab7b97008bc522bab96867dd3; push run 52193109215 and PR run 52193129498 on the same branch at 2e6e43d053a51221e88f1da0a52e9d26f9870a1f. Logs show the missing panel list and `Error: docs/art-review/missing-panels.md is out of date; run python scripts/art_review.py --write`.

Fixed by: `scripts/red_runs.py` matches the exact out-of-date error and names K-155; test uses the real run 52194949613 log sample. The panel art check stays unchanged.

Did not work: grouping the run by the panel list line `- panels/issue-03... p24` left it unclassified; that line only shows the panel list, not the failing gate.

Guard: manual - `scripts/red_runs.py` matches the stale generated doc error; regenerate the doc on the branch before push.

Prevention (K-155): after panel art changes, run `python scripts/art_review.py --write` and commit the updated `docs/art-review/missing-panels.md` with the panel change; run `python scripts/art_check.py` before push.

Status: closed.

## 2026-12-28 - reader build failed because a script page panel is missing its image (K-156) - VacuaInterval-GraphicNovel

Seen: 2026-12-27

Symptom: GraphicNovel `ci.yml` `checks` failed in `Reader build` with `Error: script/issue-02/script.md: page 1 panel 1 is missing its image` or `... page 1 panel 4 is missing its image`.

Cause (K-156): the branch `script/issue-02/script.md` names a page panel image that does not exist in the checkout, so `.github/workflows/ci.yml` step `Reader build` (`python scripts/build_reader.py`) stops. Possible causes checked: (1) the branch added or changed a script page before adding the matching panel image file; (2) LFS materialization did not provide the image on the runner; (3) a file rename or wrong path in `script.md`. Evidence picks (1): the error names a specific script page and panel, the earlier `Panel art checks` output lists the same issue-02 panels as missing images, and the run fails only when `build_reader.py` opens the absent image.

Evidence: push run 52186610944 and PR run 52186659951 on `c17-first-drawn-panels` commit 89919b3a9db468db7a2e2a8b3f7a6f4c4b9f4654; push run 51786686404 and PR run 51786706300 on `c4-issues-02-03` commit b531cf394c553c41f8d60527be79b2749fc0332a. Logs show `Error: script/issue-02/script.md: page 1 panel 4 is missing its image` and `... page 1 panel 1 is missing its image`.

Fixed by: `scripts/red_runs.py` matches the exact reader-build missing-image error and names K-156; test uses the real run 52186610944 log sample. The reader build check stays unchanged.

Did not work: mapping the whole group to one cause by its p24 key line hid that Reader build and Doc truth check failed for different reasons.

Guard: manual - `scripts/red_runs.py` matches the reader-build missing-image error; add the named panel image or fix the script reference on the branch.

Prevention (K-156): add every panel image named by `script/<issue>/script.md` before pushing, or update the script to reference an existing panel; run `python scripts/build_reader.py` before push.

Status: closed.

## 2026-12-28 - Doc truth check failed because a STATUS.md line was too long (K-157) - VacuaInterval-GraphicNovel

Seen: 2026-12-27

Symptom: GraphicNovel `ci.yml` failed in `checks` (`Doc truth check`) and `canon-live` (`Live canon reference checks`) with `1 problem(s): - docs/STATUS.md: line 15: line is too long (2473 characters; max 2000)` and `Error: docs/STATUS.md: line 15: line is too long (2473 characters; max 2000)`.

Cause (K-157): line 15 of `docs/STATUS.md` grew to 2473 characters, above the 2000-character doc truth limit. `.github/workflows/ci.yml` runs `python scripts/doc_truth_check.py` in `Doc truth check` and `python scripts/canon_live_check.py --canon ../canon` in `canon-live`; both checks read the same `docs/STATUS.md` line and reject it. Possible causes checked: (1) the generated or edited STATUS.md line exceeded the limit; (2) stale main/canon status content; (3) line-ending or encoding change in STATUS.md. Evidence picks (1): the log gives the exact line number, length and limit, and both independent jobs report the same single problem.

Evidence: push run 52187806951 and PR run 52187810537 on `c17-first-drawn-panels` commit 7c4b71cb9d4735409483eb817226913648e8f62f. Logs show `- docs/STATUS.md: line 15: line is too long (2473 characters; max 2000)` in `canon-live` and `Error: docs/STATUS.md: line 15: line is too long (2473 characters; max 2000)` in `checks`.

Fixed by: `scripts/red_runs.py` matches the exact docs/STATUS.md line-too-long error and names K-157; test uses the real run 52187806951 log sample. Both checks stay unchanged.

Did not work: treating the key line `- panels/issue-03... p24` as the cause left the run unclassified; the failure is the overlong STATUS.md line.

Guard: manual - `scripts/red_runs.py` matches the overlong STATUS.md line; wrap or regenerate the line on the branch before push.

Prevention (K-157): keep every `docs/STATUS.md` line at or under 2000 characters; after status or panel changes run `python scripts/doc_truth_check.py` and `python scripts/canon_live_check.py --canon ../canon` before push.

Status: closed.

## 2026-12-28 - weekly audit treated real P58 findings as a crashed check (K-158) - pre-push-audit

Seen: 2026-12-28

Symptom: the weekly-audit run 52271024908 failed at step 8 with `A P1-P20 check did not run in this audit.` even though steps 3 to 7 succeeded and the audit had real findings.

Cause (K-158): the crash guard used `grep -qE ": (P1-P20|P58) "` on `findings-only.txt`, which matched every real P58 finding such as `KingVacua/Orca/tests/...: P58 ...`, set `crashed=1`, and failed the run. The crash marker is only the line `: P58 the check did not run (exit N)`.

Evidence: job log for run 52271024908, job 161647808593, step 3 shows real P58 findings for ApollyonCore, Helios, Orca, VacuaInterval-GraphicNovel and vacua-site, with no `P58 the check did not run` line and no P1-P20 crash line; step 8 then failed with `A P1-P20 check did not run in this audit.` The workflow line was `if grep -qE ": (P1-P20|P58) " "$work/findings-only.txt"; then`.

Fixed by: narrowed the crash guard in `.github/workflows/weekly-audit.yml` to `if grep -qE ": (P1-P20|P58) the check did not run " "$work/findings-only.txt"; then`, so only the real crash marker sets `crashed=1`. Added `tests/test_check_all.py::WeeklyStepTest::test_a_real_p58_finding_is_not_a_crash_but_a_p58_crash_is`, which extracts the exact guard pattern and proves a real P58 finding does not match while P1-P20 and P58 `the check did not run` lines do.

Did not work: weakening step 8 or removing P58 crash detection would hide a P58 check that actually failed to run; matching only `: P58 ` treated all normal P58 findings as crashes.

Guard: manual - `tests/test_check_all.py::WeeklyStepTest::test_a_real_p58_finding_is_not_a_crash_but_a_p58_crash_is` locks the exact crash marker pattern; keep the crash guard matching `the check did not run`, not a rule name alone.

Prevention (K-158): a crash marker is a sentence a workflow writes itself, not any finding from a rule. Match `: P1-P20 the check did not run ` or `: P58 the check did not run `, and test both a real finding and a real crash after changing the weekly workflow.

Status: closed.

## 2026-12-28 - schedule health called normal GitHub scheduler gaps STALE (K-159) - pre-push-audit

Seen: 2026-12-28

Symptom: schedule health run 52271016054 failed with 6 STALE workflows and exited 1 at 09:58 UTC, while every one of the 6 had recent successful runs and no API errors.

Cause (K-159): P61 compared the last run age only with the cron gap (2 expected gaps plus fixed grace), but GitHub Actions runs these 15 minute and 30 minute schedules every 2 to 4 hours in normal operation. The fixed 2 hour grace was below the observed normal cadence, so all six quiet-for-2-to-4-hours workflows were reported STALE.

Evidence: run 52271016054 job 161647790118 step 3 printed `77 scheduled workflows across 18 repositories: 71 OK, 6 STALE, 0 FAILING, 0 NEVER RAN, 0 UNKNOWN, 0 parse errors, 0 API errors.` and `Allow-list hid 0 workflows.` The six STALE lines had ages 2h56m to 3h53m with thresholds 2h30m (15 minute crons) and 3h (30 minute crons). Their newest runs were at 06:05Z to 07:02Z and were alternating `schedule` and `workflow_dispatch` successes about every 2 to 4 hours; historical gaps over 50 runs had a median of about 2 to 2.6 hours and a p90 of about 4 to 4.8 hours.

Fixed by: kept the grace constants (1 hour, 2 hours for gaps of 1 hour or under) and the empty allow-list, and changed `scripts/schedule_health.py` to record `observed_gap_minutes` from the median of the three gaps between the four newest readable runs when at least four runs exist. The effective gap is the larger of the cron gap and the observed gap, and the stale threshold, grace and JSON fields use that effective gap. A dead workflow whose normal history is 15 minutes still fails after 2 hours 30 minutes, while a workflow whose normal history is about 2.6 hours is not called STALE between its normal runs. Added `tests/test_schedule_health.py::ScheduleHealthTest::test_observed_scheduler_cadence_prevents_false_stale` and updated the P61 docs and README rows; the shipped allow-list stays empty and the pinned grace-window test stays unchanged.

Did not work: widening the fixed grace again or adding the six workflows to `contract/schedule-health-allow.json` would hide a truly dead schedule later; keeping the cron-only threshold repeated the same false STALE that K-80 had already tried to fix with a fixed grace.

Guard: manual - `tests/test_schedule_health.py` pins the grace constants, the empty allow-list and the observed-cadence regression; keep the effective gap from observed runs instead of widening the fixed grace.

Prevention (K-159): when a scheduled workflow's real cadence is slower than its cron because of GitHub scheduler delay, compare the last run with its recent observed cadence as well as the cron gap. Do not widen fixed grace constants or add allow-list entries to hide a healthy workflow; prove a dead workflow still turns STALE with the new boundary.

Status: closed.

## 2026-12-28 - self-check dispatched runs that already existed outside its 30-run window (K-160) - pre-push-audit

Seen: 2026-12-28

Symptom: pre-push-audit self-check at 09:57:56Z reported `last: null, reason: "no run on main"` for several scheduled workflows and dispatched `weekly-audit`, `schedule health`, `repository organizer report`, `schedule-reliability` and `stale recycler` in the same minute, though those workflows already had runs on main.

Cause (K-160): self-check assessed workflows from one repo-wide call, `/repos/<repo>/actions/runs?branch=main&per_page=30`. That newest-30 list fills with high-frequency runs, so older weekly and daily workflow runs fall outside it and look absent. The assess step then marks them `no run on main` and `heal` dispatches them by hand, which is why both failed workflows started at the same minute.

Evidence: `status/health.json` on the status branch shows the 09:57:56Z pre-push-audit self-check entry with `last: null, reason: "no run on main"` and dispatches for those workflows, and the two failed runs 52271024908 and 52271016054 both have event `workflow_dispatch` by `github-actions[bot]` at 09:58 UTC. The self-check script had the single global query at `_run_locked`.

Fixed by: added `fill_missing_main_runs` in `.github/self-check/self_check.py` and `scripts/self_check.py`; after the repo-wide list it makes one bounded per-workflow list-runs call on `main` (`per_page=5`) only for scheduled workflows missing from that list, then merges and sorts the runs by time before `assess`. A workflow with a recent run is no longer dispatched, while a workflow whose fetched newest run is really quiet still is. Added `tests/test_self_check.py::RunTest::test_a_workflow_missed_by_the_repo_wide_window_is_not_dispatched` and `test_a_quiet_workflow_outside_the_window_is_still_dispatched`.

Did not work: enlarging the single repo-wide list still drops older workflows on a busy repository, and removing the dispatch path would stop real missed schedules from healing.

Guard: manual - `tests/test_self_check.py::RunTest::test_a_workflow_missed_by_the_repo_wide_window_is_not_dispatched` and `test_a_quiet_workflow_outside_the_window_is_still_dispatched` lock the per-workflow fill behavior; keep both self-check script copies identical.

Prevention (K-160): never treat absence from a repo-wide newest-runs page as proof a workflow never ran. Query each missing scheduled workflow by file with a small bounded page, and prove both "already ran, do not dispatch" and "really quiet, still dispatch" in tests.

Status: closed.

## 2026-12-28 - automations ci failed after shared self-check sync (K-161) - automations

Seen: 2026-12-28

Symptom: `main` run 52305236084 of workflow `ci` failed at 13:30:15Z in job `test` step `Run tests` after PR #58 synced the shared self-check scripts from canonical.

Cause (K-161): PR #58 updated `.github/self-check/heal_missed_schedules.py` to the canonical expected-gap rule (`gap = workflow["period_minutes"]; if age <= gap:`) and kept the legacy threshold, but `tests/scheduler.test.mjs` still pinned the old exact line `age <= 2 * workflow["period_minutes"]`. The synced copy was right; the repo test checked old bytes instead of the rule.

Evidence: run 52305236084 job `test` failed at step 4 `Run tests`; `npm test` locally failed `tests/scheduler.test.mjs` test `catch-up rules stay in the self-check scheduler scripts` with `AssertionError [ERR_ASSERTION]: heal staleness threshold was removed`, expected `/age <= 2 \* workflow\["period_minutes"\]/`. The Python suite ran 24 tests OK, and `events` and `self-check template` passed on the same head.

Fixed by: changed the `tests/scheduler.test.mjs` assertion to check the expected-gap rule and the legacy threshold by rule, not exact old bytes, and added a test that the healer skips inside the expected gap before dispatch. The carrier-sync check for this class is to run the target repo's full test command on the sync branch before merge. No check was weakened, no skip was added, and other workflows were left alone.

Did not work: no separate failed attempt was recorded; retrying the same sync without running the target repo's tests on the sync branch repeats the same red.

Guard: manual - `tests/scheduler.test.mjs` guards the catch-up rules and the expected-gap skip order; automations `ci` runs `npm test` on every pull request and push.

Prevention (K-161): before a carrier sync merges a shared file into a repo, run that repo's full CI test command on the sync branch (for automations, `npm test`, including both Node and Python tests) and merge only when every job passes; then check the newest `main` run after merge. Never merge on shared-drift checks alone.

Status: closed.

## 2026-12-28 - shared-file carrier sync could merge with a red target test or red main run (K-162) - pre-push-audit

Seen: 2026-12-28

Symptom: a shared-file sync could pass its own diff checks and merge while the target repository's own tests or newest main run were red, because the carrier-sync rule lived only in words.

Cause (K-162): the K-161 rule was manual. Nothing proved the sync branch changed only the shared file plus its expected generated docs, detected and ran the target repository's own test command on a fresh clone of the sync branch under a time cap, or read the newest main workflow runs on the new main SHA after merge. A sync with a second changed file, no test command, a skipped step, or a main run that was failure, timed_out or startup_failure could merge unnoticed.

Evidence: K-161 records the red automations main run after PR #58 synced the shared self-check file while the repository test still pinned old bytes; Orca #62/#63, Stocks #33/#34, VacuaInterval #126/#127, Canon #48/#49, automations #57/#58, bridge #30/#31 and site #184 each changed one shared file with no repo workflow running the target test command on the sync branch. Guard dry runs on KingVacua/automations, KingVacua/Orca and KingVacua/Stocks-Financial each printed the branch scope, detected test command (`npm test`, `make test` and `python3 -m pytest`) and the step c main-run plan without touching a repository.

Fixed by: added `scripts/carrier_sync_guard.py` with three ordered steps that stop on the first failure: branch existence and changed-file scope against `config/shared-files.json`; test command detection and execution in a fresh sync-branch clone with a time cap; and newest main workflow runs on the new main SHA failing on failure, timed_out or startup_failure. Added headless guard tests for a second changed file, a missing test command, a red main run, dry-run output and a self-break extra file that fails then passes after restore. Documented the commands, the missing-test-command path and the no-merge-with-red-or-skipped-step rule in the generated runbook source, added rule P115, updated the guard-break report and the knowledge script-rule list, and regenerated the runbook and no-automated-guard report. No existing check was weakened and no other workflow was changed.

Did not work: relying on the words of K-161 let the next sync skip the target test command and the main-run check; checking only shared-file drift does not run the target repository's tests or read the new main runs.

Guard: P115

Prevention (K-162): before a shared-file sync merges, run `python3 scripts/carrier_sync_guard.py --repo KingVacua/<repo> --branch <sync-branch>` and require steps a and b to pass; after merge rerun it or pass the new main SHA so step c passes. When step b finds no test command, add a real test command to the target repository and do not merge; never merge with a red or skipped step, and use `--dry-run` first to print the plan.

Status: closed.

## 2026-12-28 - daily organizer report repeated the same findings with no change from day to day (K-163) - pre-push-audit

Seen: 2026-12-28

Symptom: the daily Repository Organizer report repeated the same findings each day. A reader could not tell which findings were new, which were fixed since the last report and which were still open.

Cause (K-163): `scripts/repo_organizer.py` saved each day's report as a snapshot only. It kept `reports/organizer/<date>.json` with the report lines and a finding count, but it kept no list of findings by rule and target and did not read an earlier report. It also had no match key, so a finding that moved could not be compared across days.

Evidence: reports/organizer/2026-12-24.json to 2026-12-28.json each hold only `schema_version`, `date`, `summary`, `repositories` and `guard_lines`; the Markdown report has a title, one summary line and repository sections with no change part. Parsing the 2026-12-28 report finds 11 findings, equal to its `summary.findings` of 11.

Fixed by: added `finding_items`, `guard_finding_items`, `finding_key` and `compare_findings` in `scripts/organizer_core.py`; a finding is keyed by repository, rule and target (issue number, file path, label, branch name or template name), never by line position. `scripts/repo_organizer.py` now reads the newest earlier saved report on main (`reports/organizer/<date>.json` with a date before today), rebuilds its findings from the saved report lines so older reports with no finding list also compare, and writes a "Change since the last report" part with new, fixed and still-open findings to the Markdown and JSON report. When no earlier report exists it says so plainly and lists every finding as new. The existing summary line and every existing report part and line are unchanged. Added six tests in `tests/test_repo_organizer_report.py::ChangeSinceLastReportTest` for a fixed finding, a new finding, a still-open finding, no earlier report, matching by rule and target when a finding moves, and matching independent of list order. Updated `docs/REPOSITORY-ORGANIZER.md`, `docs/RUNBOOK.md` and `reports/no-automated-guard.md`.

Did not work: counting findings only cannot say which finding changed; matching by line number or list index breaks when a finding moves or a new one appears above it.

Guard: manual - `tests/test_repo_organizer_report.py::ChangeSinceLastReportTest` locks the new, fixed, still-open and no-earlier-report lists and matching by repository, rule and target; no P rule covers the organizer change part yet.

Prevention (K-163): a daily report must show what changed since the last report: new findings, fixed findings and still-open findings. Match findings by repository, rule and the target they flag (issue number or file path), not by line position, so a finding that moves is still the same finding. When there is no earlier report, say so plainly and list every finding as new. Keep the existing summary line and report parts unchanged, and run `python3 -m unittest tests.test_repo_organizer tests.test_repo_organizer_hosts tests.test_repo_organizer_report` after changing the organizer report.

Status: closed.

## 2026-12-28 - organizer could only report missing templates and could not add them safely (K-164) - pre-push-audit

Seen: 2026-12-28

Symptom: the daily Repository Organizer report lists `missing templates: issue template, pull request template` for KingVacua/pre-push-audit and KingVacua/db-hygiene-audit, but the organizer had no way to show the exact files it would add or to add them safely under a switch.

Cause (K-164): the organizer only printed a report. `scripts/organizer_hosts.py` sent GET requests only, there was no preview for the two template files, no switch that allows a template pull request, and no write path that refuses an existing template or leaves the merge to a person. A write path added without a preview and a default-off switch would let a tool change another repository before the owner saw the exact file content.

Evidence: reports/organizer/2026-12-28.md lists `missing templates: issue template, pull request template` under both live repositories; `config/organizer.json` had only the master switch and one switch per repository; `scripts/organizer_templates.py` did not exist.

Fixed by: added the top-level switch `allow_template_pull_requests`, `false` by default, to `config/organizer.json` and its check in `scripts/repo_organizer.py`; added `scripts/organizer_templates.py` with `--preview --repo <owner/name>`, which prints both files with full content and path and writes nothing, and `--write --repo <owner/name>`, which opens exactly one pull request on a new branch with `.github/ISSUE_TEMPLATE/issue.md` and `.github/PULL_REQUEST_TEMPLATE.md` only when the switch is true and the repository is on. The write path refuses plainly when the switch is off, when the repository is not listed or is off, when an issue template or a pull request template already exists, or when the branch already exists; it never force-pushes and never overwrites a template. The pull request title and body name the files and say a person must merge it by hand; it has no auto-merge marker and the tool never merges it. Added `tests/test_organizer_templates.py` with `FakeHost` for a preview that writes nothing, the switch off refusal, the switch on one pull request, an existing template refusal, a repository with both templates gets no pull request, an existing branch refusal and the shipped config switch off. Updated `docs/REPOSITORY-ORGANIZER.md`, `README.md`, `docs/RUNBOOK.md` and `reports/no-automated-guard.md`. The daily report path, the label path and every workflow were left alone, and the switch stays `false` in the merged config.

Did not work: no separate failed attempt was recorded; opening a pull request without checking existing files could overwrite a hand-written template, and auto-merging a content change would take the review away from the owner.

Guard: manual - `tests/test_organizer_templates.py::PreviewTest` and `WriteSwitchTest` lock the preview, the default-off switch, one pull request only, the existing-template refusal and the hand-merge body; no P rule covers the template write path yet.

Prevention (K-164): before a tool writes content into another repository, give the owner a preview that prints the exact files, paths and full content, keep the write switch off by default in config, and require the switch to be turned on after the owner sees the preview. Refuse when the target file already exists or the branch already exists; never force-push and never overwrite an existing template. Content changes never auto-merge: open one pull request with a clear title and body that says a person must merge it by hand. Run `python3 scripts/organizer_templates.py --preview --repo KingVacua/pre-push-audit` and `python3 -m unittest tests.test_organizer_templates` after changing the template preview or write path.

Status: closed.

## 2026-12-28 - organizer report showed issue numbers with no title or link (K-165) - pre-push-audit

Seen: 2026-12-28

Symptom: the daily Repository Organizer report listed `issues with no label: #66, #89` for a repository, so a reader had to open every issue by hand to know what each number was about.

Cause (K-165): `scripts/organizer_hosts.py` kept only the issue number for an open issue with no label, `scripts/organizer_core.py` printed only the numbers, and the saved JSON report had no issue title or link next to the number.

Evidence: `scripts/organizer_core.py` built the unlabeled line with `"#%d" % number` only; `scripts/organizer_hosts.py` stored `unlabeled.append(number)`.

Fixed by: the GitHub host now keeps the title and `html_url` for each open issue with no label from the open issues list. When one issue has no title or link there, the host sends at most one extra GET request for that issue. If the title still cannot be read, the line says `(title was not read)` and the report still finishes. Each line now reads `#66 "Fix the login button" - [open issue #66](https://github.com/KingVacua/pre-push-audit/issues/66)` and each JSON repository entry has `unlabeled_issues` with `number`, `title` and `url`. The finding parser still maps the old and new lines to the same issue number, so the change-since-last-report part is unchanged. Added tests in `tests/test_repo_organizer.py::IssueTitleTest` for a titled issue, an issue whose title is read once from the detail call, an unreadable title, and a report with no issues, plus a line-shape match test in `tests/test_repo_organizer_report.py::ChangeSinceLastReportTest`. Updated `docs/REPOSITORY-ORGANIZER.md`, `docs/RUNBOOK.md` and `reports/no-automated-guard.md`. The template tool and every workflow were left alone.

Did not work: no separate failed attempt was recorded; a report that fails the whole run for one unreadable issue title, or that reads the same issue more than once, hides the other findings or wastes API calls.

Guard: manual - `tests/test_repo_organizer.py::IssueTitleTest` and `tests/test_repo_organizer_report.py::ChangeSinceLastReportTest` lock the title and link line, the single issue read, the unreadable-title fallback and the JSON issue entry; no P rule covers organizer issue lines yet.

Prevention (K-165): a report line that names an issue should show the issue title and a link, not only its number, and the JSON report should carry the same title and url next to the number. Read each issue at most once, keep the old and new line shapes matched to the same issue number for the change-since-last-report part, and never fail the whole report for one unreadable issue title: print the number, say plainly that the title was not read, and finish. Run `python3 -m unittest tests.test_repo_organizer tests.test_repo_organizer_hosts tests.test_repo_organizer_report` after changing organizer issue lines.

Status: closed.

## 2026-12-29 - dropped high-frequency schedule left healer quiet and a rate-limited token made PR preflight fail (K-166) - pre-push-audit

Seen: 2026-12-29

Symptom: the schedule health run 52408663587 failed at the step "Check every scheduled workflow" with three STALE schedules: `.github/workflows/heal-schedules.yml`, `.github/workflows/heartbeat.yml` and `.github/workflows/live-breaks.yml`. The pr preflight run 52404972226 failed at the step "Check every open pull request in every contract repo" with HTTP 403 for all 18 contract repositories, so the run said `PR preflight: 18 repositories could not all be checked; not marked clean.` and exited 2.

Cause (K-166): GitHub drops high-frequency schedules on a busy repository. The 30-minute heal-schedules workflow was dropped with the other high-frequency schedules, and the healer had no independent trigger path, so it could not heal itself. In the same window the shared GitHub token hit its rate limit: the shared request layer had no retry that treats HTTP 403 or 429 as a rate-limit response, did not read `x-ratelimit-remaining` or `retry-after`, and did not back off before retrying. The API-heavy schedules also sat close together.

Evidence: schedule health run 52408663587 attempt 2 job 162146039060 printed `KingVacua/pre-push-audit .github/workflows/heal-schedules.yml cron='1,31 * * * *' expected_gap=30m last_run=2026-12-28T21:26:52Z last_success=2026-12-28T21:26:52Z state=STALE reason='last run is 3h 7m old, older than 2 gaps (cron 30m, observed normal gap 1h 1m) plus 1h grace (3h 2m)'`, `KingVacua/pre-push-audit .github/workflows/heartbeat.yml cron='2,17,32,47 * * * *' expected_gap=15m last_run=2026-12-28T20:43:47Z state=STALE reason='last run is 3h 50m old'` and `KingVacua/pre-push-audit .github/workflows/live-breaks.yml cron='4,34 * * * *' expected_gap=30m last_run=2026-12-28T20:44:18Z state=STALE reason='last run is 3h 50m old'`. Other schedules in the same repository fired in that window, so the repository was not disabled. pr preflight run 52404972226 attempt 1 job 162102548555 printed `Scan error: api error: HTTP 403 on GET /repos/KingVacua/ApollyonCore/pulls?page=1&per_page=100&state=open` for all 18 repositories, then `PR preflight: 18 repositories could not all be checked; not marked clean.` and `##[error]Process completed with exit code 2.`. The 00:33 attempt 2 job log shows a separate scan conflict on one repository, and attempt 3 passed.

Fixed by: added `scripts/github_request.py` with bounded retry for HTTP 403, 429 and 5xx responses, exponential backoff, `retry-after` and `x-ratelimit-reset` waits, and case-insensitive reads of `x-ratelimit-remaining` and `retry-after`; after the last attempt a 403 still raises with its reason and header facts. `scripts/schedule_health.py`, `scripts/schedule_map.py`, `scripts/ecosystem_report.py` (the read client used by `scripts/pr_preflight.py`) and `scripts/open_repeat_issues.py` now use this shared layer. Added a `heal-backstop` job to `.github/workflows/check-workflows.yml` on pushes to main and the twice-daily schedule that runs `scripts/dispatch_heal_schedule.py` to dispatch `.github/workflows/heal-schedules.yml`, so a dropped 30-minute schedule still gets dispatched. Staggered pr preflight to 01:56, 07:56, 13:56 and 19:56 UTC and schedule health to 16:41 UTC. Added tests for 403 retry and final failure, header parsing, schedule health and pr preflight retries, a dropped high-frequency schedule dispatched from the check-workflows backstop, and schedule spacing. No check was weakened or deleted and only the trigger path, schedule times and shared request code were changed in workflows.

Did not work: retrying only 429 and 5xx errors left HTTP 403 rate limits unanswered; a plain retry with no header wait can hit the same limit again; keeping the healer only on its own high-frequency schedule lets it stay dropped when GitHub drops that schedule; a failed read still must not mark a repository clean.

Guard: manual - `tests/test_github_request.py`, `tests/test_heal_backstop.py` and `tests/test_schedule_stagger.py` lock the 403/429 retry, header reads, final 403 failure, backstop dispatch and schedule spacing; no P rule covers this request path yet.

Prevention (K-166): put the healer on an independent low-frequency path that still fires, such as a backstop job in the twice-daily workflow checker, and keep a test that proves dispatch from that path. Shared GitHub API requests must retry 403 and 429 with backoff, read `x-ratelimit-remaining` and `retry-after`, and still fail with the HTTP reason after the last attempt; never mark a repository clean when a request was not read. Keep API-heavy schedules staggered, and run `python3 -m unittest tests.test_github_request tests.test_heal_backstop tests.test_schedule_stagger tests.test_schedule_health tests.test_pr_preflight` after changing this path.

Status: closed.

## 2026-12-29 - stale external schedules looked like a scheduler-window fault (K-167) - pre-push-audit

Seen: 2026-12-29

Symptom: schedule health run 52484723604 on main 3772b67 failed at the step "Check every scheduled workflow" with `79 scheduled workflows across 18 repositories: 76 OK, 3 STALE, 0 FAILING, 0 NEVER RAN, 0 UNKNOWN, 0 parse errors, 0 API errors.` The three STALE workflows were `KingVacua/VacuaInterval-Canon` `heal-schedules.yml` and `self-check.yml` and `KingVacua/vacua-site` `services-live.yml`.

Cause (K-167): GitHub dropped the scheduled triggers in two external repositories; the checker was right. Canon last ran both workflows at 03:53Z and vacua-site `services-live.yml` last ran at 04:55Z, while the check started at 08:47Z and read the run list at 08:48Z. The cron gap was already used (30m for the 30-minute cron and 15m for the 15-minute cron), the observed normal gap of 37m was already used, the threshold was 3h 14m for Canon and 3h for vacua-site, and there were 0 API errors. Canon's own heal run at 03:53Z was 4h 54m before the check, not after it started. The external repos had no independent path for their own healer, so their dropped schedules stayed quiet until their healer workflows were dispatched by hand at 09:12Z.

Evidence: run 52484723604 job log line `KingVacua/VacuaInterval-Canon .github/workflows/heal-schedules.yml cron='1,31 * * * *' expected_gap=30m last_run=2026-12-29T03:53:06Z last_success=2026-12-29T03:53:06Z state=STALE reason='last run is 4h 54m old, older than 2 gaps (cron 30m, observed normal gap 37m) plus 2h grace (3h 14m)'`, line `KingVacua/VacuaInterval-Canon .github/workflows/self-check.yml cron='9,24,39,54 * * * *; 7 4 1 * *' expected_gap=15m last_run=2026-12-29T03:53:17Z state=STALE reason='last run is 4h 54m old, older than 2 gaps (cron 15m, observed normal gap 37m) plus 2h grace (3h 14m)'` and line `KingVacua/vacua-site .github/workflows/services-live.yml cron='14,44 * * * *' expected_gap=30m last_run=2026-12-29T04:55:52Z last_success=2026-12-29T04:55:52Z state=STALE reason='last run is 3h 52m old, older than 2 expected gaps plus 2h grace (3h)'`. The summary line had 0 UNKNOWN and 0 API errors. Canon run history showed no run after 03:53Z until the manual dispatch run 52488724992 at 09:12:43Z.

Fixed by: `scripts/schedule_health.py` now reads the scan start time and, when a workflow is STALE, reads the repo's own `heal-schedules.yml` and `self-check.yml` run lists; a successful healer run at or after the scan start rechecks the stale workflow and forgives that stale snapshot for this scan, while a quiet repo with no post-start healer run stays STALE. An HTTP 403 or 429 refusal is still an `UNKNOWN` error with the clear line `GitHub API refused the request (HTTP 403); not marked clean or stale`, never a STALE result. No grace, threshold or allow-list was widened. Added tests for the real Canon cadence still failing when quiet, the post-start self-heal recheck and forgiveness, and the clear API refusal error. Dispatched the existing `heal-schedules.yml` workflows in `VacuaInterval-Canon` and `vacua-site` to recover their schedules; no workflow in either repo was edited.

Did not work: blaming the freshness window, the check start time or an API refusal did not match the log; the log showed fresh run reads, the observed gap already in use and 0 API errors. Widening the window or allow-listing the three workflows would hide real silence next time.

Guard: P61

Prevention (K-167): when P61 reports STALE, first compare each `last_run` with the check start and read the repo's healer run history before changing thresholds; check the summary line for `0 API errors`. Never widen the grace, expected gap or allow-list to clear a STALE line. Compare the repo's own cron gap with the observed gap and keep the check failing when the schedule really went quiet. An external repo whose healer schedule can be dropped needs its own independent low-frequency backstop, which is the owner's decision. Run `python3 -m unittest tests.test_schedule_health` after changing schedule health.

Status: closed.

## 2026-12-29 - four external repos had no low-frequency backstop for a dropped healer schedule (K-168) - pre-push-audit, VacuaInterval-Canon, vacua-site, vacua-bridge, Orca

Seen: 2026-12-29

Symptom: when GitHub dropped the high-frequency schedules in `VacuaInterval-Canon`, `vacua-site`, `vacua-bridge` and `Orca`, their 30-minute `heal-schedules.yml` healer stayed quiet with no independent trigger path. Only a hand dispatch of each healer recovered the missing runs, so the same drop could leave every schedule in those repos silent again.

Cause (K-168): `pre-push-audit` had a low-frequency `heal-backstop` job in its twice-daily workflow checker after K-166, but the four external repos had only the 30-minute healer schedule and the 15-minute self-check schedule. Both are high-frequency schedules that GitHub can drop together. No low-frequency workflow in those repos dispatched the healer on its own, so a dropped healer schedule had no path back until a person dispatched it by hand.

Evidence: schedule health run 52484723604 showed `KingVacua/VacuaInterval-Canon` healer and self-check STALE since 2026-12-29T03:53Z and `KingVacua/vacua-site` `services-live.yml` STALE since 2026-12-29T04:55Z, and run 52493002975 found `KingVacua/vacua-bridge` healer and self-check STALE since 2026-12-29T03:59Z. Recovery needed hand dispatches of `heal-schedules.yml` in `VacuaInterval-Canon` (09:12Z), `vacua-site` (09:12Z), `vacua-bridge` (09:43Z) and `Orca` (09:47Z). The four repos held `.github/workflows/heal-schedules.yml` and `.github/self-check/heal_missed_schedules.py`, and each healer run was healthy when dispatched; none held a low-frequency backstop workflow.

Fixed by: added the canonical `.github/workflows/heal-backstop.yml` template as `templates/heal-backstop.yml` in `pre-push-audit`, and copied it to the four repos with only the cron minute changed: `VacuaInterval-Canon` at `12 4,16 * * *`, `vacua-site` at `20 4,16 * * *`, `Orca` at `21 4,16 * * *` and `vacua-bridge` at `34 4,16 * * *` UTC. Each workflow runs twice a day, on pushes to `main` and by hand, and holds only `contents: read` and `actions: write` to dispatch that repository's own `heal-schedules.yml` through the shared `scripts/dispatch_heal_schedule.py` and `scripts/github_request.py`. The existing healer decides which scheduled workflows are truly missing and never dispatches a fresh one; no healer check, threshold, timeout or existing workflow was changed. The shared-files table now lists the backstop workflow, the dispatch script and the shared request layer, and the four repos stay in step on the shared-drift check. Added tests in `tests/test_heal_backstop.py` that lock the low-frequency template shape and prove the backstop dispatches a stale workflow and does nothing when every workflow is fresh. Regenerated `docs/RUNBOOK.md`.

Did not work: no separate failed attempt was recorded; copying only the healer workflow did not help because its own 30-minute schedule was the path that GitHub dropped, and raising the healer frequency or grace would not add an independent trigger.

Guard: manual - `tests/test_heal_backstop.py` locks the low-frequency template shape, the stale dispatch and the fresh no-op; no P rule covers the backstop dispatch path yet.

Prevention (K-168): every repository that relies on an own-repo healer keeps one low-frequency backstop workflow that dispatches the healer on an independent schedule, on pushes to `main` and by hand, with a staggered cron minute. Change the shared template and scripts once in `pre-push-audit`, sync every carrier copy so the shared-drift check stays clean, and keep only the cron minute different per repository. Never weaken the healer or widen its gap to hide a dropped schedule. Run `python3 scripts/check_shared_drift.py <repo> --table config/shared-files.json --canonical-dir .` and `python3 -m unittest tests.test_heal_backstop tests.test_heal_own_schedules tests.test_shared_drift` after changing this path.

Status: closed.

## 2026-12-29 - stale workflows waited twice their gap before a backstop could dispatch them (K-169) - pre-push-audit, VacuaInterval-Canon, vacua-site, vacua-bridge, Orca

Seen: 2026-12-29

Symptom: the healer on `KingVacua/vacua-site` reported `audit-poll.yml`, `live-watch.yml`, `services-live.yml` and `tech-problems.yml` each 2 h 24 m old against a 15 or 30 minute gap, and had to dispatch all four. The low-frequency backstops from K-168 ran only twice a day and only dispatched `heal-schedules.yml`, so a dropped schedule could sit well past twice its expected gap before any dispatch.

Cause (K-169): each backstop only posted a dispatch for `heal-schedules.yml` and did not check scheduled workflows itself. The backstop cadence was twice a day while the shortest watched gaps were 15 minutes, so a stale workflow or a dropped healer could wait hours. There was also no per-dispatch run summary line and no `Schedule drift dispatch` issue to record what the backstop dispatched.

Evidence: the `KingVacua/vacua-site` healer run on 2026-12-29 reported `audit-poll.yml`, `live-watch.yml`, `services-live.yml` and `tech-problems.yml` each 2 h 24 m old against 15 or 30 minute gaps and dispatched all four. The four backstop workflows used `12 4,16 * * *`, `20 4,16 * * *`, `21 4,16 * * *` and `34 4,16 * * *` UTC, and `scripts/dispatch_heal_schedule.py` only dispatched `heal-schedules.yml`.

Fixed by: extended `scripts/dispatch_heal_schedule.py` (shared exact to the four carrier backstops) to read every scheduled workflow in its own checkout, read each newest `main` run through the built-in token, dispatch only a workflow older than twice its expected cron gap, skip fresh, active, skipped and never-run workflows, write one line per dispatch to the run summary with repo, workflow, last run age and expected gap, upsert exactly one issue titled `Schedule drift dispatch` and never write a comment, and report an unreadable repository or workflow without failing the run. Replaced `templates/heal-backstop.yml` with a short-cadence backstop that grants `issues: write` on its job only and uses clash-free explicit cron minute lists that also satisfy P34 (no range with a step): `VacuaInterval-Canon` `0,5,10,15,20,25,30,35,40,45,50,55 * * * *` (5 min against a 15 min shortest gap), `vacua-site` `4,10,16,22,28,34,40,46,52,58 * * * *` (6 min against a 15 min shortest gap), `Orca` `2,8,14,20,26,32,38,44,50,56 * * * *` (6 min against a 15 min shortest gap) and `vacua-bridge` `3,8,13,18,23,28,33,38,43,48,53,58 * * * *` (5 min against a 15 min shortest gap); the canonical template keeps `1,11,21,31,41,51 * * * *` as a reference phase that overlaps none of the copies. Updated `scripts/check_shared_drift.py` P57 to compare expanded minute sets for comma and stepped cron phases so a copy passes only when its firing minutes are disjoint from the canonical minute field, and added P57 tests for disjoint and overlapping stepped minutes. Added four tests in `tests/test_heal_backstop.py`, one per backstop repo, that feed a fake workflow list with one workflow stale beyond twice its gap, one just inside it and one with no runs ever, assert exactly one dispatch for the stale workflow, assert the summary line and the single issue, and assert an unreadable repository is reported without failing the run. Updated the `heal-backstop` job in `.github/workflows/check-workflows.yml` with `issues: write` and the same stale dispatch script. Regenerated `docs/RUNBOOK.md`.

Did not work: no separate failed attempt was recorded; the K-168 twice-daily healer-only backstop was the path that left the four vacua-site workflows 2 h 24 m old.

Guard: manual - `tests/test_heal_backstop.py` locks the template shape, the per-repo cadence coverage, the stale-only dispatch, the single issue and the unreadable-repo path; `tests/test_shared_drift.py` locks disjoint stepped-minute phases.

Prevention (K-169): a schedule backstop must itself read every scheduled workflow in its repository including the collector workflows, dispatch only workflows older than twice their expected gap, and run on a cadence at most half the shortest watched gap so no stale workflow waits longer than needed before a dispatch. Write one run-summary line per dispatch with repo, workflow, last run age and expected gap; open or update exactly one `Schedule drift dispatch` issue and never write a comment; report unreadable repos without failing the run. When half the shortest gap is not a valid cron period, say so and use the closest clash-free cron phase. Sync the shared template and script across the four carriers and rerun P57, P60 and `python3 -m unittest tests.test_heal_backstop tests.test_shared_drift tests.test_heal_own_schedules` after changing this path.

Status: closed.

## 2026-12-29 - schedule healer trusted a hand-listed gap and dispatched 1-minute overruns (K-170) - pre-push-audit, VacuaInterval-Canon, vacua-site, vacua-bridge, Orca

Seen: 2026-12-29

Symptom: the `KingVacua/vacua-site` healer dispatched `audit-poll.yml` and `live-watch.yml` when their newest run was 16 minutes old against a 15 minute cron gap. A one-minute scheduler overrun is not a real missed schedule, and both workflows still had their normal next run due.

Cause (K-170): the shared own-repo healer and low-frequency backstop trusted the workflow record's hand-listed `period_minutes` value and did not recompute the expected gap from the workflow's own cron expression. The own-repo healer also dispatched whenever `age > gap`, so a 1-minute overrun counted as a miss. A missing, unparsable or stale hand-listed gap number was not reported as an error.

Evidence: `scripts/heal_missed_schedules.py` used `gap = workflow["period_minutes"]` and `if age <= gap:`, and `scripts/dispatch_heal_schedule.py` parsed `workflow.get("period_minutes")` without comparing it with the workflow's `crons`. `KingVacua/vacua-site` `audit-poll.yml` had cron `'8,23,38,53 * * * *'` and `live-watch.yml` had cron `'*/15 * * * *'`; both give a 15 minute expected gap, and both were dispatched at 16 minutes old.

Fixed by: added `workflow_gap_minutes()` and `parse_listed_gap_minutes()` to the shared `scripts/heal_missed_schedules.py`. The helper derives the expected gap from the workflow's own `crons` with the existing cron expansion and takes the smallest gap across multiple crons. It parses the hand-listed `period_minutes` (a number or a short `15m`, `6h`, `1d` duration) and raises a plain error when it is missing, cannot be parsed, or differs from the cron gap by more than one minute. The own-repo healer and `scripts/dispatch_heal_schedule.py` now call this one shared helper, print a plain error and fail the check without dispatching on a bad hand-listed gap. The own-repo healer skips a run inside `gap + 1 minute`, so 16 minutes old against a 15 minute gap is skipped, while twice the gap (30 minutes old) still prints `would dispatch` in dry-run and dispatches. Synced the canonical healer and backstop scripts to the shared-file carrier copies. Added fixture tests in `tests/test_heal_own_schedules.py` for a workflow twice its cron gap old that is flagged and would dispatch, and a workflow one minute over its gap that is not flagged, plus tests that a missing, unparsable or mismatched hand-listed gap fails the check. Added backstop validation tests in `tests/test_heal_backstop.py` and regenerated `docs/RUNBOOK.md`.

Did not work: no separate failed attempt was recorded; widening the gap or adding a workflow exemption would hide a real missed run, and trusting the hand-listed number would let the reported gap drift away from the cron expression.

Guard: manual - `tests/test_heal_own_schedules.py` locks the cron-derived gap, the one-minute tolerance, the twice-gap dispatch fixture, the one-minute-overrun fixture and the failure cases; `tests/test_heal_backstop.py` locks the same rule in the shared backstop script; no P rule covers the gap value yet.

Prevention (K-170): derive every scheduled workflow's expected gap from its own cron expression. Keep a hand-listed gap only as a checked value and fail the check when it is missing, cannot be parsed, or differs from the cron by more than one minute. Do not dispatch a run that is only one minute over its gap; GitHub scheduler jitter and the 30-minute healer cadence can see a 15-minute job at 16 minutes. Change the shared helper once in `pre-push-audit`, sync every shared-file copy, and run `python3 scripts/check_shared_drift.py <repo> --table config/shared-files.json --canonical-dir .` and `python3 -m unittest tests.test_heal_own_schedules tests.test_heal_backstop tests.test_shared_drift` after changing this path.

Status: closed.

## 2026-12-29 - schedule health flaked when live run history changed between runs (K-171) - pre-push-audit

Seen: 2026-12-29

Symptom: the flake report issue #310 named `schedule health (check)` as the worst test, with 2 flakes in 30 days and last seen 2026-12-29 09:38 UTC. Two red runs on `main` that day (08:47 UTC and 09:38 UTC) went green on a later run of the external workflows they watched.

Cause (K-171): the check reads live run history through the API, so its verdict changes when external runs land between attempts. The checker was right at the snapshot it took. Run 52484723604 at 08:47 UTC reported `KingVacua/VacuaInterval-Canon` `heal-schedules.yml` and `self-check.yml` STALE since 03:53 UTC and `KingVacua/vacua-site` `services-live.yml` STALE since 04:55 UTC; the Canon healer was dispatched by hand at 09:12:43 UTC (run 52488724992) and made the same workflows fresh. Run 52493002975 at 09:38 UTC reported `KingVacua/vacua-bridge` `heal-schedules.yml` and `self-check.yml` STALE since 03:58 UTC; the vacua-bridge healer was dispatched by hand at 09:43:54 UTC (run 52493816315) and rerun 52495181544 on the same commit `d772620` at 09:52 UTC passed. The older ledger flake on commit `da3d6b80` (runs 51461655819 at 23:16 UTC and 51463811631 at 23:29 UTC on 2026-12-23) has the same shape: 9 STALE became 54 OK. The red logs had 0 UNKNOWN and 0 API errors, and the ages were well past their thresholds (4h 54m vs 3h 14m, 5h 40m vs 4h 52m, 3h 52m vs 3h), so a tight boundary tolerance, a mid-read dispatch error or a hand-listed period was not the cause; the period is derived from the cron since K-80 and K-170. The remaining weakness was implicit clock reads in helper entry points and an undocumented one-minute future timestamp tolerance.

Evidence: run 52484723604 job log line `KingVacua/VacuaInterval-Canon .github/workflows/heal-schedules.yml cron='1,31 * * * *' expected_gap=30m last_run=2026-12-29T03:53:06Z last_success=2026-12-29T03:53:06Z state=STALE reason='last run is 4h 54m old, older than 2 gaps (cron 30m, observed normal gap 37m) plus 2h grace (3h 14m)'`, line `KingVacua/vacua-site .github/workflows/services-live.yml cron='14,44 * * * *' expected_gap=30m last_run=2026-12-29T04:55:52Z last_success=2026-12-29T04:55:52Z state=STALE reason='last run is 3h 52m old, older than 2 expected gaps plus 2h grace (3h)'`, summary `79 scheduled workflows across 18 repositories: 76 OK, 3 STALE, 0 FAILING, 0 NEVER RAN, 0 UNKNOWN, 0 parse errors, 0 API errors.` and `##[error]Process completed with exit code 1.`. Run 52493002975 job log line `KingVacua/vacua-bridge .github/workflows/heal-schedules.yml cron='1,31 * * * *' expected_gap=30m last_run=2026-12-29T03:59:23Z last_success=2026-12-29T03:59:23Z state=STALE reason='last run is 5h 40m old, older than 2 gaps (cron 30m, observed normal gap 1h 56m) plus 1h grace (4h 52m)'`, summary `79 scheduled workflows across 18 repositories: 77 OK, 2 STALE, 0 FAILING, 0 NEVER RAN, 0 UNKNOWN, 0 parse errors, 0 API errors.` and `##[error]Process completed with exit code 1.`. Rerun 52495181544 on commit `d772620` at 09:52 UTC printed `79 scheduled workflows across 18 repositories: 79 OK, 0 STALE, 0 FAILING, 0 NEVER RAN, 0 UNKNOWN, 0 parse errors, 0 API errors.`.

Fixed by: `scripts/schedule_health.py` now resolves one UTC scan timestamp at the entry of each run through `resolve_now()` and passes that same timestamp to every comparison, including `check_findings` (`scan_local` and `build_report`). The tolerance rule is explicit in `beyond_future_tolerance()` and `is_stale_age()`: a run or first-commit timestamp up to `FUTURE_TOLERANCE_MINUTES = 1` minute after the scan start is accepted, a later timestamp is UNKNOWN clock skew, and a last run exactly at the stale threshold is OK while only a strictly older run is STALE. No grace, gap, threshold or allow-list was widened and the check still fails on a genuinely stale workflow. Documented the one-timestamp and tolerance rule in `docs/SCHEDULE-HEALTH.md` and `README.md`. Added `test_repeated_runs_with_same_input_are_stable_and_use_one_timestamp` and `test_scan_timestamp_tolerance_rule` in `tests/test_schedule_health.py`; repeated scans of the same fixture with a ticking fake clock give identical JSON and read the clock once.

Did not work: no separate failed attempt was recorded; changing the run ages, widening the grace, adding an allow entry or marking the stale workflows OK would hide a real missed schedule.

Guard: P61

Prevention (K-171): schedule health reads live external run data; take one UTC timestamp at the start of the run and use it for every age, cron and threshold comparison and for the report. Keep the one-minute future tolerance explicit and keep the stale boundary strict; never widen grace or allow-list to clear a STALE line. Compare a red run's `last_run` and healer run times with the rerun before calling it a code flake: a healer dispatch between runs explains a same-commit red then green. Run `python3 -m unittest tests.test_schedule_health` after changing schedule health.

Status: closed.

## 2026-12-29 - auto-heal could dispatch a healer on every repeated scan (K-172) - pre-push-audit

Seen: 2026-12-29

Symptom: `scripts/schedule_health.py --auto-heal` dispatched a repository healer for each visible STALE workflow on every scan. A STALE workflow that stayed stale until the next run, or a scan that was repeated within the same expected gap window, could dispatch the same healer again and again. The first auto-heal version had no memory of a dispatch inside the gap window and no per-scan guard against duplicate work.

Cause (K-172): `auto_heal_report()` called `dispatch_workflow()` once for every visible STALE record. It did not read the healer workflow's own recent runs before dispatch, so it could not tell that a healer run from the previous scan was still inside the current expected gap window. It also did not deduplicate a target inside one scan. A scan repeated on a schedule, or a stale workflow that stays stale until the healer run lands, could create a dispatch storm. A missing or blocked token also had no dedicated blocked path for every stale workflow.

Evidence: the code in `scripts/schedule_health.py` looped over every STALE record and called `client.dispatch_workflow(repo, target)` without a run-history check. The new tests in `tests/test_schedule_health_heal_guard.py` reproduce the shape: one STALE workflow dispatched once on scan one, skipped on scan two at five minutes inside a 15-minute expected gap, and allowed again only after 16 minutes; three STALE workflows across three repositories dispatch exactly three times, once each; three STALE workflows in one repository share one healer dispatch and the others report a clear skip; and three STALE workflows with a missing or blocked token dispatch nothing and print one failed line for each workflow.

Fixed by: `auto_heal_report()` now reads the newest run of the target healer with `list_runs()` before dispatch. It skips a dispatch when the newest healer run is inside the workflow's expected gap window and the stale finding is not newer than that healer run. A re-dispatch is allowed after one expected gap has elapsed since the last healer run, or when a fresh STALE finding appears after a success (`last_run` newer than the healer run). Within one scan, each `(repo, workflow)` is handled once and each `(repo, target)` is dispatched once; duplicate targets report `heal_action=skipped` with `heal_reason`, and a failed target is not retried in that scan. A missing token marks every affected STALE workflow `heal_action=failed` and makes no dispatch call; a blocked token reports every affected workflow failed and does not retry that target in the scan. STALE still exits 1 and no existing check or threshold was changed. The JSON and plain output add `heal_reason`, and the summary adds `heal_skipped`.

Did not work: no separate failed attempt was recorded; letting the script dispatch again with no healer-history check or re-dispatching each STALE record in one scan would recreate the storm. Adding the secret or hiding STALE would not fix the code loop.

Guard: P61

Prevention (K-172): before auto-dispatching a healer, read that healer's newest run and compare its age with the watched workflow's expected gap window. Within one scan, key dispatch attempts by repository and target, and key stale records by repository and workflow. Keep one clear failed line for every workflow when the token is missing or blocked, and keep STALE failing. Run `python3 -m unittest tests.test_schedule_health tests.test_schedule_health_followups tests.test_schedule_health_heal_guard` after changing auto-heal. A future change that removes the healer-history read, changes the gap comparison to an unguarded dispatch, loops dispatch per STALE record without a target key, or drops the blocked-token line will fail these tests.

Status: closed.

## 2026-12-30 - canonical shared-file home was missing from the shared-files table (K-173) - pre-push-audit

Seen: 2026-12-30

Symptom: The scheduled `pre-push-audit.yml` run 52807340210 failed the `shared-drift` job in step "Check shared-file drift (P65)" while the `audit` job passed every gate. P65 reported two findings: `KingVacua/pre-push-audit/scripts/dispatch_heal_schedule.py:1` exists at a shared-file path, but `config/shared-files.json` does not list `KingVacua/pre-push-audit` under that entry, and the same for `KingVacua/pre-push-audit/scripts/github_request.py`. There was no byte drift in any other repository.

Cause (K-173): the `heal-backstop-script` and `github-request` entries in `config/shared-files.json` listed only the four carrier repositories (`KingVacua/Orca`, `KingVacua/VacuaInterval-Canon`, `KingVacua/vacua-bridge` and `KingVacua/vacua-site`). `KingVacua/pre-push-audit` is the canonical home of both scripts and its own code imports them, so it carries both canonical files at the shared paths. P65 checks every contract repository that has a file at a shared path, including the canonical repository, and flagged the canonical copies as unlisted. Nothing had to be deleted or edited: the table was behind the repository.

Evidence: the failed scheduled run 52807340210 on main `4f986a9b` reported exactly two P65 findings for `KingVacua/pre-push-audit` at `scripts/dispatch_heal_schedule.py` and `scripts/github_request.py`, with `drift (18 repos, 146 copies, 2 drift)`. Fresh depth-1 clones of all 18 contract repositories showed the copies are byte-identical to canonical and only these two entries omit `KingVacua/pre-push-audit`.

Fixed by: added `KingVacua/pre-push-audit` in alphabetical order to the `repos` list of the `heal-backstop-script` and `github-request` entries in `config/shared-files.json`, and updated the shipped-table count expectation in `tests/test_shared_drift.py` from 4 to 5 carriers for those two entries. No copy, workflow or checker was changed. P65 and P57 still compare every listed and unlisted copy strictly.

Did not work: no separate failed route was needed. Deleting the scripts from `pre-push-audit` would break its own imports and tests, and skipping the canonical repository in P65 would loosen the check and hide future unlisted copies.

Guard: P65

Prevention (K-173): a repo that is the canonical home of a shared file must be listed under that file in `config/shared-files.json`, and P65 should be run locally after any change to the shared table. When adding a shared-file entry or changing a `repos` list, include `KingVacua/pre-push-audit` if it carries the canonical path, keep the list alphabetical, and run `python3 scripts/check_shared_drift.py . --repo-name KingVacua/pre-push-audit --clones clones --table config/shared-files.json --canonical-dir . --contract contract/contract.json --p65` on fresh contract clones. A future change could re-introduce the red check by adding a new canonical shared file whose entry omits `KingVacua/pre-push-audit`, or by removing the canonical repository from an entry while the file remains. The weekly P65 run, PR `shared-drift` job and local fresh-clone check catch that finding.

Status: closed.

## 2026-12-30 - schedule coverage audit needed a safe API route for newest runs (K-174) - pre-push-audit

Seen: 2026-12-30

Symptom: the first real `schedule_coverage_audit.py` scan across the contract clones reported `Schedule coverage: 85 scheduled workflows across 18 repos; 0 hard gaps, 9 soft gaps. 2 API errors.` The two API errors were both in `KingVacua/vacua-site`: `.github/workflows/site-self-check.yml` and `.github/workflows/store-integrity.yml` returned `GitHub API refused the request (HTTP 403); newest run unknown` on the per-workflow fallback call. Those two workflows were not in the newest 100 workflow runs returned by the repository runs list, so the script fell back to the per-workflow runs endpoint. The rest of the scan read every scheduled workflow, its jobs and timeouts, its cron reading and the newest run on `main`.

Cause (K-174): the newest-run lookup reads one repository runs page (`per_page=100`) and falls back to the per-workflow runs endpoint when a workflow is not on that page. GitHub refused the fallback call with HTTP 403 while `x-ratelimit-remaining` was not zero, then later the unauthenticated IP quota reached zero. The script correctly reported the API error instead of calling the workflow missing or clean. The audit had to prove which cause applied before trusting or fixing the route.

Evidence: a direct `curl` of the same percent-encoded workflow path (`/repos/KingVacua/vacua-site/actions/workflows/.github%2Fworkflows%2Fsite-self-check.yml/runs?branch=main&per_page=1`) returned HTTP 200, so the path encoding was not the cause. The workflow list and runs endpoints answered with runs for both workflows, so a disabled or absent workflow was not the cause. A direct Python `Client.newest_run` call then returned run `52376861349` (`success`, `2026-12-28T20:14:59Z`) for `site-self-check.yml` and run `52624912695` (`success`, `2026-12-29T22:12:02Z`) for `store-integrity.yml`, so the first route failed from a transient API refusal, not from bad data. Later `curl https://api.github.com/rate_limit` showed `x-ratelimit-remaining: 0`, which confirms the unauthenticated script can exhaust the 60-call hourly quota when it runs repeatedly without a token.

Fixed by: added `scripts/schedule_coverage_audit.py`, `docs/schedule-coverage.md`, fixtures under `tests/fixtures/schedule_coverage/`, `tests/test_schedule_coverage.py` and `.github/workflows/schedule-coverage.yml`. The audit reads the contract repos read-only, lists every scheduled workflow with name, cron plain reading and next fire time in America/Chicago, job timeouts, `workflow_dispatch` presence and newest run on `main`. It reports hard gaps (unparsable cron, no newest run in the last 7 days, job without `timeout-minutes`) and soft gaps (no `workflow_dispatch`, less often than weekly, newest run failed). Report mode prints one summary line and one table and exits 0; `--check` exits 1 only on hard gaps. The weekly workflow runs `--check` with `secrets.GH_TOKEN || github.token` and `actions: read` so the API uses an authenticated quota in CI.

Did not work: no separate failed route after the first real scan. Three possible causes were checked before accepting the result: (1) URL encoding of the workflow path in the API call - same encoded path with `curl` returned 200; (2) disabled or missing workflow or no run history - the runs endpoint returned runs for both workflows; (3) API refusal or quota throttle - the error carried HTTP 403, the unauthenticated quota later reached 0, and a direct call returned both newest runs. Treating the 403 as "no run" would have been a false hard gap, so the script keeps API errors visible as `API error` and does not count them as missing runs.

Guard: manual - `tests/test_schedule_coverage.py` locks the four known cron readings and next America/Chicago times, the clean fixture, every hard and soft gap kind, report mode exit 0, `--check` exit 1 on hard gaps, `--check` exit 0 on soft-only gaps, and the printed API error line; the fixtures are under `tests/fixtures/schedule_coverage/`. No P rule covers this report yet.

Prevention (K-174): run the schedule coverage audit with an authenticated token in CI (the workflow uses `secrets.GH_TOKEN || github.token`) so the newest-run lookup does not hit the anonymous hourly quota. If a row shows `API error`, check the endpoint directly and rerun before calling the workflow missing; never turn an API refusal into `no newest run`. Keep the hard-gap list strict: only unparsable cron, no newest run on `main` in the last 7 days, and a scheduled job without `timeout-minutes` fail `--check`. When adding a scheduled workflow, give every job a `timeout-minutes` value, add `workflow_dispatch`, and check the cron reading in `docs/schedule-coverage.md` with the fixture tests.

Status: closed.

## 2026-12-30 - schedule coverage could miss a quiet schedule removal and stale soft gaps (K-175) - pre-push-audit

Seen: 2026-12-30, on `KingVacua/pre-push-audit` after PR #320 added the schedule coverage audit and the first weekly workflow.

Symptom: the audit printed only the live scan, so a workflow that quietly dropped its `on: schedule:` block disappeared from the report instead of becoming a hard gap. A job with a huge timeout passed, a newest run from a different workflow with the same display name could look valid, and the soft gap list lived only in the run log. A person had to read every old log to find the soft gaps, and a scheduled workflow could lose `workflow_dispatch` without a local checker rule failing.

Cause (K-175): the audit had no committed snapshot to compare against, no review file written on each run, and no path-only check on the newest run. It checked only a missing timeout, not a timeout above 60. Rule P88 checked `workflow_dispatch` through the external process guard, but no local `check_all` rule failed a scheduled workflow that lost its manual trigger.

Evidence: `schedule_coverage_audit.py` had no `--write-snapshot`, no `docs/schedule-gaps.md` writer, and `_timeout_value` accepted any integer. Three break tests in `tests/test_schedule_coverage.py` failed before the fix: dropping the legal cron and `schedule:` block from the clean fixture left the report with no hard gap; changing `timeout-minutes` from 10 to 999 passed; and returning a run with `workflow=.github/workflows/other.yml` and the same display name passed as a valid newest run. `tests/test_scheduled_dispatch.py` proved P116 fails a scheduled workflow with no `workflow_dispatch`.

Fixed by: added `data/schedule-coverage.json` and snapshot helpers in `scripts/schedule_coverage_audit.py`; a removed scheduled workflow or cron is now a hard gap, an added one is printed with a `--write-snapshot` flag, and only `--write-snapshot` writes the snapshot. Added `docs/schedule-gaps.md` and a writer that rewrites one row per soft gap on every run. Added the timeout above 60, below 1 and newest-run-for-another-workflow hard gaps. Added rule P116 in `scripts/check_scheduled_dispatch.py`, wired it into `scripts/check_all.py`, `scripts/knowledge_check.py`, `README.md` and `tests/test_check_all.py`, and added `tests/test_scheduled_dispatch.py`. Updated `docs/schedule-coverage.md` and `docs/OPERATIONS.md`. No other repository was edited and no existing check was weakened.

Did not work: keeping the snapshot empty and treating every run as clean; making an added workflow a hard gap so a planned new schedule fails CI before review; comparing newest runs by workflow display name; checking only a missing timeout; relying only on the API process guard for `workflow_dispatch`; editing another repo or weakening P88.

Guard: P116 - `scripts/check_scheduled_dispatch.py` runs in `scripts/check_all.py` on every checkout and fails a workflow with an `on: schedule:` trigger and no `workflow_dispatch`, naming the file, line and K-175; `tests/test_scheduled_dispatch.py` proves the failure and passing cases.

Prevention (K-175): keep `data/schedule-coverage.json` committed and change it only with `--write-snapshot` after reviewing the printed added workflows; treat a removed schedule as a hard gap and restore it or accept it with an explicit snapshot update. Rewrite `docs/schedule-gaps.md` on every run so the soft gap list never goes stale. Match newest runs by workflow file path, not display name, and keep timeout-minutes between 1 and 60. Run `python3 scripts/check_all.py . --repo-name KingVacua/pre-push-audit`, `python3 -m unittest tests.test_schedule_coverage tests.test_scheduled_dispatch`, and `python3 scripts/schedule_coverage_audit.py --check` after changing the audit, a scheduled workflow or its timeout.

Status: closed.

## 2026-12-30 - workflow permissions had no read-only cross-repo report (K-176) - pre-push-audit

Seen: 2026-12-30, on `KingVacua/pre-push-audit` after the schedule coverage audit was added.

Symptom: the repository had local rules P37, P73 and P79 for one checkout, but no read-only report across all contract repositories that names workflows with no top-level `permissions:` block, `write-all`, a write scope no step uses, a job that widens the top-level access, or an untrusted checkout under `pull_request_target` or `workflow_run`. A risky workflow in another repo stayed invisible until a site-specific checker failed.

Cause (K-176): the existing permission checks run per repository inside `check_all.py` and P79 has its own write allowlist and job model. There was no small audit script or weekly job that reads every workflow in every contract repo and prints the exact top-level and job-level permissions beside each finding. There was also no split between hard findings that should fail CI and soft findings that should be reviewed without failing every repo at once.

Evidence: before the fix there was no `scripts/permissions_audit.py`, no `docs/permissions-audit.md`, no `.github/workflows/permissions-audit.yml` and no `tests/test_permissions_audit.py`. The new fixtures cover clean, no block, write-all, unused write, widened job and `pull_request_target` checkout. `tests/test_permissions_audit.py` proves each finding kind, exact permission values, report mode exit 0, `--check` exit 1 only on write-all or untrusted checkout, and contract errors exit 2.

Fixed by: added `scripts/permissions_audit.py`, `docs/permissions-audit.md`, `.github/workflows/permissions-audit.yml`, fixtures under `tests/fixtures/permissions_audit/` and `tests/test_permissions_audit.py`. The audit scans every contract repo read-only through the API or local clones, records top-level and job-level permissions, prints the exact summary line and a table, and runs `--check` weekly on Thursday at 03:37 America/Chicago. Updated `docs/OPERATIONS.md` counts and row, `data/schedule-coverage.json` for the new scheduled workflow, and the money test expected count. No other repository was edited and no existing check was weakened.

Did not work: relying only on per-repo P37/P73/P79; making every finding fail `--check`; checking only a top-level block; treating `permissions: {}` as missing; flagging `write-all` only at top level; adding an allowlist that hides real unused writes; editing another repo.

Prevention (K-176): give every workflow the smallest permissions it uses: a top-level `permissions: {}` or read-only block and job-level blocks that grant only scopes with a clear step call. Never use `permissions: write-all`. Do not combine `pull_request_target` or `workflow_run` with a checkout of untrusted code. Run `python3 scripts/permissions_audit.py --contract contract/contract.json --check` after adding or changing a workflow, and `python3 -m unittest tests.test_permissions_audit` after changing the audit. Keep the weekly permissions audit job and its `workflow_dispatch` trigger in place.

Guard: manual - `.github/workflows/permissions-audit.yml` runs `scripts/permissions_audit.py --check` every Thursday and by hand; `tests/test_permissions_audit.py` locks each finding kind and both hard kinds.

Status: closed.

## 2026-12-30 - pre-push-audit permission findings had no per-repo ratchet (K-177) - pre-push-audit

Seen: 2026-12-30, acting on the `KingVacua/pre-push-audit` findings from `scripts/permissions_audit.py`.

Symptom: the permissions audit reported 65 soft findings in this repository: 24 `unused write` and 41 `widened job`, across 22 workflows. The repository had the weekly cross-repo report from K-176, but no ratchet that compared this repository with a reviewed baseline, so a new permission finding could enter without the weekly `--check` failing (it fails only on `write-all` and `untrusted checkout`).

Cause (K-177): the audit reads workflow YAML only, while most of this repository's workflows call local Python scripts from their steps (`dispatch_heal_schedule.py`, `organizer_report_merge.py`, `owner_dues.py`, `stale_recycler.py`, and others). A write scope used only through a local script (`issues`, `actions`, `contents` or `pull-requests`) looked unused in the YAML scan, and every needed write scope on a job block looked widened against the read-only top-level block required by P37. There was no per-repository snapshot and no `--check-repo` comparison, and no PR route that failed only when this repository gained a new finding. Cutting a needed write scope would have broken the job that opens issues, comments, pushes, opens a pull request or approves a workflow run; moving it to the top level would violate P37 and widen every job.

Evidence: before edits the local audit for this repo printed `Permissions audit: 30 workflows across 1 repos; 65 findings: 0 no block, 0 write-all, 24 unused write, 41 widened job, 0 untrusted checkout.` P73/P79 step tracing showed each granted write scope had a step or local-script call that needed it (for example `organizer_report_merge.py` approves a report PR's own runs with `actions: write`, `new_customer_issue.py` needs `issues: write`, and `stale_recycler.py --open-pr --comment` needs `contents`, `pull-requests` and `issues` write). The first cut removed job-level blocks that repeated top-level `contents: read` in `check-workflows.yml` (`process-guard`, `runtime-check`, `check`) and in `permissions-audit.yml` (`audit`). P73 (K-88) failed each job with `has no permissions: block while the workflow sets a top-level list`; the blocks were restored with comments describing the read scope each step needs (the `permissions-audit.yml` job comment names its checkout and audit steps). No write scope was unused, so the 65 reviewed findings stayed and are recorded in `data/permissions-audit.json`.

Fixed by: added `--check-repo`, `--checkout`, `--snapshot` and `--write-snapshot` to `scripts/permissions_audit.py`, added `data/permissions-audit.json` with the reviewed findings for `KingVacua/pre-push-audit`, added a `pull_request` trigger and a local-checkout ratchet step to `.github/workflows/permissions-audit.yml`, and kept the weekly all-repo `--check` plus the ratchet for this repository only. Added tests for snapshot writes, known findings passing, a new finding failing, another repository's finding not failing this ratchet, a missing snapshot failing closed, and the local checkout route. Updated `docs/permissions-audit.md` with the cut-then-prove method and ratchet, updated the permissions audit row in `docs/OPERATIONS.md`, and kept the existing permission comments on the restored job blocks. Restored the four repeated job-level read blocks after P73 failed (the `permissions-audit.yml` job comment names its checkout and audit steps); no write scope was cut and no other repository was edited.

Did not work: removing repeated job-level read blocks (`check-workflows.yml` `process-guard`, `runtime-check`, `check` and `permissions-audit.yml` `audit`) because P73 (K-88) requires an explicit job `permissions:` block when the workflow has a top-level list; restoring the blocks did not clear any finding. Cutting any of the 24 unused-write scopes did not work either (each is used by a named script or step and would break its job), and moving write scopes to the top level would violate P37 and widen every job. Treating every finding as a failure in the all-repo `--check` would fail other repositories; leaving the snapshot absent or silently allowing a new finding when it is missing would weaken the ratchet.

Prevention (K-177): before changing a workflow permission, list the repository findings, read the step and any local script it calls, keep only scopes those steps need, and add a comment naming the step or script when a job-level write is kept. Keep an explicit job-level `permissions:` block even when it repeats the read-only top-level list, because P73 (K-88) requires it; do not remove it as redundant. Do not lower the count by deleting a used scope; record reviewed findings in `data/permissions-audit.json` with `--write-snapshot` only after all jobs pass. Run `python3 scripts/permissions_audit.py --repo KingVacua/pre-push-audit --checkout . --check-repo --snapshot data/permissions-audit.json` on PRs and after workflow changes; remove a finding and update the snapshot when a scope is genuinely cut. The PR trigger and weekly ratchet fail a new finding in this repository only, and `tests/test_permissions_audit.py` locks the snapshot comparison.

Guard: manual - `.github/workflows/permissions-audit.yml` runs the ratchet weekly and on pull requests to this repository; `tests/test_permissions_audit.py` locks snapshot write, new-finding failure, other-repo isolation and missing-snapshot failure.

Status: closed.

## 2026-12-30 - public repositories outside the contract had no documented exclusion (K-178) - pre-push-audit

Seen: 2026-12-30, in `KingVacua/pre-push-audit` main run `52861986147`, workflow `workflow checker`, step `Check every repository`.

Symptom: the workflow checker printed two `::warning::` annotations saying `KingVacua/perplexity-mcp-tools` and `KingVacua/kalshi-trading-bot` are public on GitHub but not in the contract, and the run failed at the same step. The two warnings were not the failure cause: the run summary showed `Findings: 1`, the existing `KingVacua/vacua-site/.github/workflows/ci.yml:801: P3 pip requirement pip-audit has no version` finding. There was no documented way to record why a public repository stays outside the contract, so every run repeated the warnings and the gap was not written down with an owner follow-up.

Cause (K-178): `contract/contract.json` had only `repos`, and `scripts/repo_list.py` warned about every public non-fork non-archived repository not in that list. Covering `KingVacua/perplexity-mcp-tools` would fail P9 and P24 because it has no workflow files (0 workflows; 0 permissions findings), so it needs a new workflow in that repository first. Covering `KingVacua/kalshi-trading-bot` would open a large repair in that repository: 3 workflows, 57 `check_all.py` findings in a local run (P2, P3, P9, P13, P17, P25, P37, P45, P60, P73, P78, P83; the checker skips P25 for other repositories, leaving 51), 6 P24 pin findings, and 3 permissions-audit `unused write` findings for top-level `actions: write`. This change is limited to `KingVacua/pre-push-audit`, so neither repository can be added to `repos` without editing another repository or weakening a check. `KingVacua/vacua-site` is in the contract and its P3 pin stays queued for the site chat; it must not be touched here.

Evidence: `python3 scripts/repo_list.py --contract contract/contract.json` returned exit 0 and exactly those two warnings; the run log for `52861986147` showed `- Repositories checked: 18`, `- Findings: 1`, rule `P3`, and the vacua-site line, then `Process completed with exit code 1`. A local `permissions_audit.py` scan of the two checkouts gave `Perplexity-mcp-tools: 0 workflows across 1 repos; 0 findings` and `kalshi-trading-bot: 3 workflows across 1 repos; 3 findings: 0 no block, 0 write-all, 3 unused write, 0 widened job, 0 untrusted checkout`. Local `check_all.py --skip-p26` scans gave 2 findings for perplexity-mcp-tools (P25 and P9) and 57 for kalshi-trading-bot; `check_action_pin_agreement.py` gave 1 P24 finding for perplexity-mcp-tools and 6 P24 findings for kalshi-trading-bot. After the evidence was collected, the authenticated GitHub API showed `KingVacua/kalshi-trading-bot` as private (and `archived: false`), so `scripts/repo_list.py` now prints a notice only for the still-public `KingVacua/perplexity-mcp-tools`; the contract keeps both documented exclusions so a return to public visibility cannot slip back into an unrecorded warning.

Fixed by: added a top-level `excluded` object to `contract/contract.json` with one documented entry for each repository: `KingVacua/kalshi-trading-bot` and `KingVacua/perplexity-mcp-tools`, each with a `reason` and a `follow_up` note. `scripts/contract_model.py` now rejects an excluded entry without a non-empty `reason` and `follow_up`, and rejects a repository listed in both `repos` and `excluded`. `scripts/repo_list.py` reads documented exclusions, prints one `::notice::` with the reason and follow-up for each still-public excluded repository, and does not raise the `::warning::` for it; undocumented public repositories still warn. Added tests in `tests/test_repo_list.py` and `tests/test_contract.py` for the notice, missing follow-up, overlap, and the shipped two exclusions. Documented the rule in `contract/README.md`. Did not add either repository to `repos`, did not edit either repository, and did not touch `KingVacua/vacua-site`.

Did not work: adding either repository to `repos` and running the checker as-is. Perplexity-mcp-tools fails P9 (no workflow file) and P24 (no workflow files) until a workflow is added in that repository. Kalshi-trading-bot opens the large repair listed above (57 check_all findings and 6 P24 pin findings), which cannot be fixed from `KingVacua/pre-push-audit`. Silencing `repo_list.py` entirely would hide future undocumented public repositories, so only a named exclusion with a reason and follow-up removes the warning. Adding a skip for `KingVacua/vacua-site` or loosening P3 would weaken the checker and break the site-chat queue.

Prevention (K-178): when `scripts/repo_list.py` warns about a public repository that is not in `contract/contract.json`, first count its workflows and run `check_all.py`, `check_action_pin_agreement.py` and `permissions_audit.py` on a read-only clone. If covering it is cheap and the owning repository can be changed, add it to `repos` with its needs; otherwise add it under top-level `excluded` with a concrete `reason` and a `follow_up`, run `python3 scripts/contract.py check`, and leave the warning code in place for every repository that has no documented entry. Remove an exclusion only after its follow-up is done. Read the run summary's `Findings:` list before blaming a `::warning::` annotation for a failed checker step.

Guard: manual - `scripts/repo_list.py` reads the documented `excluded` map from `contract/contract.json`; `contract.py check` rejects a missing reason or follow-up, and `tests/test_repo_list.py` and `tests/test_contract.py` lock the notice and validation. System check: no automated guard beyond the contract validation and tests; the two excluded repositories stay visible in the contract with their follow-up notes.

Status: closed.

## 2026-12-31 - customer code sandbox could leak the full map or stop on a hang (K-179) - pre-push-audit

Seen: 2026-12-31

Symptom: the repository had a customer scan report, but no room that cloned a public repository at a pinned commit, ran the workflow audit, pip-audit and a Python build and test attempt in order under fixed limits, and kept a full private map while showing only the report front. A hanging step or a full list of findings had no rule to stop it.

Cause (K-179): the sandbox spec in services/sandbox.md and the report policy in services/report-policy.md were written for the next piece but not yet built. There was no fixed scenario script, no time limit inside the runner, and no tested split between private JSON and customer Markdown.

Evidence: before this change there was no `scripts/customer_sandbox.py`, no `.github/workflows/customer-sandbox.yml` and no `tests/test_customer_sandbox.py`. The new tests cover a report with ten findings that prints only two and omits the count, and a hanging install step recorded as `hangs past the limit` while the build still runs.

Fixed by: added `scripts/customer_sandbox.py`, `.github/workflows/customer-sandbox.yml`, `docs/customer-sandbox.md` and `tests/test_customer_sandbox.py`. The script clones at a pinned 40-character commit in a temp folder with no write token, runs inventory, the existing workflow audit, pip-audit when a Python requirements file exists, a Python-only build and test attempt, and the fixed ten-scenario list. A step that hits its 5-minute limit is recorded as `hangs past the limit` and later checks continue. The private JSON keeps all findings and scenarios; `customer.md` prints at most two heaviest items with where each starts, why it costs time and what to deal with first, and no full count. Added the manual-only workflow to `.github/workflow-state-exemptions.txt`; no other workflow and no existing check was changed.

Did not work: showing every finding would leak the full rabbit hole and invite self-fix; letting a step run without a limit would stop later checks; skipping non-Python projects in silence would hide the missing build and test result.

Guard: manual - `tests/test_customer_sandbox.py` locks the front-only rule, the hang-as-finding rule, input validation, out-of-scope reporting and the fixed scenario list; no P rule was added.

Prevention (K-179): keep the front-only rule in `render_customer_markdown` and the hang-as-finding rule in `timeout_finding` and the ordered step wrappers. Run `python3 -m unittest discover -s tests -p 'test_customer_sandbox.py'` and `python3 scripts/check_all.py . --repo-name KingVacua/pre-push-audit --skip-p26` after changing the sandbox script or workflow. Never add a full issue count or more than two items to `customer.md`, never let a hanging step stop later checks, and keep the scenario list fixed in the script rather than ad hoc.

Status: closed.

## 2026-12-31 - helper workflow token could not push workflow files (K-180) - pre-push-audit

Seen: 2026-12-31

Symptom: the helper workflow committed the sandbox tree on branch `feat/customer-sandbox-2026-12-31`, then `git push` failed with `refusing to allow a GitHub App to create or update workflow .github/workflows/customer-sandbox.yml without workflows permission`.

Cause (K-180): the helper ran with the built-in `GITHUB_TOKEN`, which is a GitHub App token. The job asked for `contents: write`, but the token still lacked the `workflows` permission. Its commit changed `.github/workflows/customer-sandbox.yml`, so GitHub refused the push even though every non-workflow file was correct.

Evidence: run 52884536587, job 163721226660, step `Decode payload and finish docs`, commit `44647c9a`. The log shows local commit `7261ed3` written, then `! [remote rejected] HEAD -> feat/customer-sandbox-2026-12-31 (refusing to allow a GitHub App to create or update workflow .github/workflows/customer-sandbox.yml without workflows permission)`; branch tip stayed `44647c9a`.

Fixed by: the helper skips `.github/workflows/` files and writes only scripts, tests, docs, knowledge notes and generated reports. Workflow files move through the pull request API, which has workflow permission. The helper stays in the PR with pinned actions, top-level empty permissions, job `contents: write`, no secrets and writes only inside this repository; after the payload it becomes a documented no-op ready to delete after merge.

Did not work: adding `contents: write` did not grant `workflows` permission. Deleting the helper workflow in the same push did not help because the same push still added another workflow file. Retrying the push with the same token failed the same way.

Guard: manual - no P rule was added; the PR review shows workflow files moved through the pull request API, and the helper workflow stays pinned, least-privilege and inside this repository.

Prevention (K-180): do not make an Actions helper workflow push workflow YAML with the built-in `GITHUB_TOKEN`. A helper may move non-workflow files with `contents: write`, but workflow files need a token with `workflows` permission or the pull request API. Keep a helper small, pinned, least-privilege and inside this repository, and delete it after merge. Run `python3 scripts/check_all.py . --repo-name KingVacua/pre-push-audit --skip-p26` after changing helper or sandbox workflows.

Status: closed.

## 2026-12-31 - manual sandbox workflow could not be dispatched before merge (K-181) - pre-push-audit

Seen: 2026-12-31

Symptom: after opening PR #325, `workflow_dispatch` for `customer-sandbox.yml` on branch `feat/customer-sandbox-2026-12-31` failed with `Workflow 'customer-sandbox.yml' not found in repository 'KingVacua/pre-push-audit', or you don't have access.` even though the file existed on the branch.

Cause (K-181): GitHub resolves workflow dispatch lookup from the default branch. The new workflow file existed only on the pull request branch, so it was not registered for manual dispatch before merge.

Evidence: three dispatch calls after PR #325 opened (branch head 77cedc5c) all returned that error; branch file `.github/workflows/customer-sandbox.yml` existed. The existing default-branch workflow `.github/workflows/__apply_sandbox.yml` accepted dispatch on the same branch.

Fixed by: running the three proof cases through the existing helper workflow `.github/workflows/__apply_sandbox.yml` on branch head 8699437d, with the same `scripts/customer_sandbox.py`, `--customers-dir customers`, 1200-second wall and 300-second step limits. The helper treats exit code 2 as a confirmed refusal, runs all three cases green, and uploads reports. Production `customer-sandbox.yml` stays manual only and will be dispatchable on main after merge. The helper becomes a no-op ready to delete.

Did not work: dispatching new filename `customer-sandbox.yml` on the branch; listing repository workflows does not make a branch-only workflow dispatchable. Dispatching a numeric workflow id for the new file failed before the workflow registered.

Guard: manual - no P rule was added; PR review checks the proof runs and K-181; the sandbox workflow stays manual only; after merge dispatch it on main.

Prevention (K-181): do not rely on workflow_dispatch for a brand-new workflow before it is on the default branch. For pre-merge proof, dispatch an existing default-branch helper workflow on the branch with the same script and flags, then remove the helper after merge; document the proof links on the PR.

Status: closed.

## 2026-12-31 - shared proof concurrency group cancelled one queued refusal run (K-182) - pre-push-audit

Seen: 2026-12-31

Symptom: three simultaneous workflow_dispatch proof runs used the same concurrency group `apply-sandbox-payload`; two ran, one was cancelled. GitHub keeps only one running and one pending run per group, and a new pending run cancels the older pending one even with `cancel-in-progress: false`.

Cause (K-182): the helper workflow used one shared concurrency group while proof jobs were dispatched at the same time for different repositories.

Evidence: run 52888487755 was cancelled, runs 52888487567 and 52888487609 succeeded after three dispatches at 02:43:57Z; branch workflow `__apply_sandbox.yml` had `group: apply-sandbox-payload`.

Fixed by: adding `run-name: Sandbox proof ${{ inputs.repository }}` and grouping concurrency by `apply-sandbox-payload-${{ inputs.repository }}` in the temporary helper; reran all three proof cases as runs 52888985013, 52888985100 and 52888985170, all success. Production `customer-sandbox.yml` uses `customer-sandbox-${{ github.ref }}` with cancel-in-progress false because one room per ref is intended.

Did not work: `cancel-in-progress: false` alone did not prevent GitHub from cancelling an older pending run in the same group.

Guard: manual - no P rule was added; PR review checks concurrency groups; the production workflow keeps one ref group, and the helper used a per-repository group.

Prevention (K-182): give separately dispatched proof or matrix jobs distinct concurrency groups by input or repository; remember cancel-in-progress false still allows only one pending run per group. Dispatch sequentially when sharing a group, and check run conclusions before citing proof.

Status: closed.
## 2026-12-31 - sandbox ran build and test on hostile content with no defusion step (K-183) - pre-push-audit

Seen: 2026-12-31

Symptom: the customer sandbox room ran its workflow audit, dependency audit and Python build and test directly on the customer checkout. A hostile workflow script, look-alike dependency, hostile config string, runaway job, bundled browser extension or tampered action had no fixed detector, no containment record, no neutralisation in a copy, and no split between private chain evidence and a level-only customer report.

Cause (K-183): the first room kept the customer checkout read-only by convention but still passed that same checkout to later checks and had no hostile-finding class. It also printed ordinary finding fields for every item, so a hostile item could reveal its path and recipe to the customer report.

Evidence: before this change there was no `scripts/intelligent_defusion.py` and no hostile-kind test. The new tests cover one or more cases for all six fixed kinds, a full room run where a hostile `setup.py` does not run its write canary, and a customer report that shows only `Hostile problem found at level medium` while the private map keeps the chain and evidence.

Fixed by: added `scripts/intelligent_defusion.py` with the fixed `HOSTILE_KINDS` list, static read-only detection, a containment record (stopped, sandbox copy only, network write cut, process tree cut), neutralisation in the copy only (quarantine to `.HOSTILE` plus marker, strip hostile lines, replace hostile strings), the chain of how the item got there and private evidence. Integrated it into `scripts/customer_sandbox.py` before any audit, build or test on the defused copy; the original checkout is digested before and after all steps. Private findings keep full chain and evidence; `render_customer_markdown` shows hostile items as level only with no path or recipe. Added `tests/test_intelligent_defusion.py` and updated `docs/customer-sandbox.md`.

Did not work: relying on a read-only convention did not stop later build and test steps from touching the checkout, and rendering ordinary finding fields would have leaked hostile paths and patterns into `customer.md`.

Guard: manual - `tests/test_intelligent_defusion.py` locks detection, containment, copy-only neutralisation, byte-identical checkout, no hostile execution and customer-report redaction; no P rule was added.

Prevention (K-183): keep hostile detection static and read-only, run it before any build or test, and give every detection one fixed kind from `HOSTILE_KINDS` with a detection method, containment record, copy-only neutralisation, chain and evidence. Never build or test the original customer checkout; digest it before and after all steps and fail the report if it changes. Keep full chain and evidence in `private.json` only; never print a hostile path, pattern, recipe or evidence in `customer.md`. Run `python3 -m unittest discover -s tests -p 'test_intelligent_defusion.py'` and `python3 scripts/check_all.py . --repo-name KingVacua/pre-push-audit --skip-p26` after changing defusion or the sandbox script.

Status: closed.

## 2026-12-31 - child browser steps could load extensions or a user profile (K-184) - pre-push-audit

Seen: 2026-12-31

Symptom: child steps in the sandbox room inherited the runner's normal home and browser configuration. A browser extension bundled in a scanned repository could be loaded and change a page opened by the room.

Cause (K-184): `_step_env` passed the parent environment without isolating the browser home, profile or extension switches.

Evidence: before this change there were no browser isolation keys or record in the room. The new defusion test checks `browser_isolation_record` returns no loaded extensions and no user profile, and that `browser_isolation_env` sets `SANDBOX_BROWSER_EXTENSIONS=none`, `SANDBOX_BROWSER_USER_PROFILE=none`, `--disable-extensions` in `CHROMIUM_FLAGS`, and an empty browser profile folder.

Fixed by: added `browser_isolation_env` and `browser_isolation_record` in `scripts/intelligent_defusion.py`, and `_step_env` now applies them to every child process. Each room gets a fresh empty home and empty browser profile, no extension folders and browser flags that disable extensions and component extensions. A bundled extension is also quarantined in the sandbox copy.

Did not work: relying on the runner's default browser profile or extension state was not safe; extension loading must be off and the profile must be empty.

Guard: manual - `tests/test_intelligent_defusion.py` checks the empty profile and extension env keys; no P rule was added.

Prevention (K-184): every child process in the sandbox room starts with a fresh empty home and empty browser profile, extension loading disabled and `--disable-extensions` in browser flags. Never inherit the runner's user profile or extension directories, and record browser isolation in the private map. Run the defusion tests after changing `_step_env` or browser isolation.

Status: closed.

## 2026-12-31 - temporary sandbox helper workflow remained after merge (K-185) - pre-push-audit

Seen: 2026-12-31

Symptom: `.github/workflows/__apply_sandbox.yml` stayed on `main` after PR #325 merged, even though its branch payload, proof runs and purpose were finished.

Cause (K-185): the pre-merge proof route added a temporary default-branch helper workflow so GitHub could dispatch proof runs before the new manual workflow existed on `main`. It was left behind as a no-op after merge.

Evidence: `git ls-tree -r --name-only HEAD .github/workflows` on `main` at `9e8bfce8` listed `.github/workflows/__apply_sandbox.yml`; its header said delete after merge.

Fixed by: deleted `.github/workflows/__apply_sandbox.yml` in this change and removed its wording from `docs/customer-sandbox.md`. `customer-sandbox.yml` remains manual only with its exemption. No other workflow was changed; the worker workflows are checked on the PR and newest main run.

Did not work: keeping a no-op helper on main adds an unnecessary workflow registration and hides the retired-name state.

Guard: P56

Prevention (K-185): delete a temporary proof helper workflow in the first change after its merge is done, remove its docs wording, and confirm the worker workflows still start on the PR and newest main run. Run `python3 scripts/check_workflow_names.py . --repo-name KingVacua/pre-push-audit` and `python3 scripts/check_all.py . --repo-name KingVacua/pre-push-audit --skip-p26` after deleting or adding a workflow file.

Status: closed.

## 2026-12-31 - product protections were missing from the sandbox room (K-186) - pre-push-audit

Seen: 2026-12-31

Symptom: the sandbox room could issue reports with no proprietary licence, no trade secret register and no report watermark. A customer report or public doc could carry the defusion map, detection rules, check names, scoring, thresholds or allowlist strings without a failing check.

Cause (K-186): the room wrote private.json and customer.md from the fixed front renderer, but product protections were not part of the product. The root `LICENSE` was MIT, there was no trade secret register or leak test, and a report had no customer slug, run id, UTC time, body hash or customer-only notice.

Evidence: before this change the root held `LICENSE` with `MIT License`, no `LICENCE`, no `docs/trade-secrets.md` and no `config/trade-secrets.json`; `scripts/customer_sandbox.py` wrote only private.json and customer.md with no watermark, and no test scanned public docs or customer.md for method strings.

Fixed by: added proprietary `LICENCE` in the name of Jermont Arthur Powell (all rights stay with him, customers get only a limited right to use the reports they buy, no method may be copied, marked not open source) and removed the MIT `LICENSE`. Added `docs/trade-secrets.md` and `config/trade-secrets.json` with six areas: defusion map, detection rules, check names, scoring, thresholds and allowlist, each with a line on how it is kept private. Added `scripts/product_protections.py` for report watermarks and the trade secret scanner. Both `customer.md` and `private.json` now carry the customer slug, run id, UTC time, short body hash and the `Issued to <slug> only.` notice. `docs/customer-sandbox.md` documents the protections.

Did not work: leaving the MIT `LICENSE` in place would still mark the product open source; adding a licence file without a leak test would let method strings drift into public docs or customer.md; a watermark without a body hash cannot show a changed body.

Guard: manual - `tests/test_product_protections.py` checks the licence terms, register coverage, no registered strings in public docs or customer.md, watermark fields, two different reports and tamper detection; no P rule was added.

Prevention (K-186): keep the proprietary `LICENCE` and the trade secret register in the same change as any new public doc or report text. Add every new method, check, weight, threshold or allowlist detail to `config/trade-secrets.json` and `docs/trade-secrets.md`. Run `python3 -m unittest discover -s tests -p 'test_product_protections.py'` after changing customer report rendering, public docs or the register. Never print a method, check name, weight, threshold or allowlist key in `customer.md`, a public page, a log, an issue or an error message.

Status: closed.

## 2026-12-31 - report and audit records could be changed with no trace (K-187) - pre-push-audit

Seen: 2026-12-31

Symptom: a run left no append-only private record of who asked, which repository and commit ran, what the room did, findings by level only and what it sent out. A changed report body or a rewritten audit line had no hash or link to notice it.

Cause (K-187): the room wrote reports as plain files and kept no audit trail. A customer report had no body hash, so a changed report could not be told from the issued one; a private run record, if added as a plain overwrite, could be rewritten without a check.

Evidence: before this change `scripts/customer_sandbox.py` wrote only `private.json` and `customer.md`, with no `audit.jsonl`, no timestamp in Minneapolis time with exact UTC behind it and no hash chain; `tests/test_customer_sandbox.py` and `tests/test_intelligent_defusion.py` had no tamper test.

Fixed by: `scripts/product_protections.py` now adds a short body hash and customer-only notice to both reports, and appends one JSON line per run to `audit.jsonl` under `customers/<slug>/reports/` with Minneapolis time and exact UTC, actor, repository, commit, room steps, findings counted by level only and sent report hashes. Each line carries `prev_hash` and `hash`; an existing trail is verified before every append. `customer-sandbox.yml` uploads `audit.jsonl` in the `sandbox-report` artifact. Added tamper tests for a changed report body and a rewritten audit line.

Did not work: a timestamp alone does not show a changed line; a plain JSON file can be rewritten; hashing only the report without a customer-only line does not state who may use it.

Guard: manual - `tests/test_product_protections.py` checks Minneapolis and UTC timestamps, the hash chain, refusal to append to a rewritten trail, report tamper detection and a full room run writing both watermarks and the audit event; no P rule was added.

Prevention (K-187): keep the report body hash and customer-only notice on both reports, and keep the audit trail append-only with one JSON line per event, Minneapolis time followed by exact UTC, and `prev_hash` plus `hash` on every line. Verify an existing trail before appending and fail loud on a broken line. Run `python3 -m unittest discover -s tests -p 'test_product_protections.py'` after changing report writing, audit fields or the artifact upload path.

Status: closed.

## 2026-12-31 - front-only test failed on watermark run id digits (K-188) - pre-push-audit

Seen: 2026-12-31

Symptom: PR #327 failed its `pre-push audit` job in `tests.test_customer_sandbox.FrontOnlyTests.test_report_with_ten_findings_prints_only_two`: `AssertionError: '10' unexpectedly found in '# Sandbox report ...'`.

Cause (K-188): the old front-only test asserted `"10" not in customer` on the whole `customer.md` file. K-186 added a watermark with the CI run id; run id `52910765539` contains `10`, so the legitimate marker broke the test. The local run used `run_id="local"` and hid the failure.

Evidence: failed run 52910765539 job 163807390700 step "Run audit gates" ended with `FAIL: test_report_with_ten_findings_prints_only_two ... AssertionError: '10' unexpectedly found`; the same test passed locally without `GITHUB_RUN_ID`.

Fixed by: the test now verifies the customer watermark with `verify_customer_watermark`, then checks `"10" not in body` only on the report body before the marker. The check that the front shows only two findings and no issue count stays in place.

Did not work: removing run id or changing the marker to hide CI run ids would violate the watermark requirement; skipping the test or dropping the no-count check would weaken a check.

Guard: manual - `tests/test_customer_sandbox.py` checks the body before the watermark and `tests/test_product_protections.py` checks watermark fields and tamper detection; no P rule was added.

Prevention (K-188): an old substring test on a whole report must be checked against the report body before the watermark, and the watermark must be verified separately. Run the affected sandbox tests with a CI-like `GITHUB_RUN_ID` set, for example `GITHUB_RUN_ID=52910765539 python3 -m unittest discover -s tests -p 'test_customer_sandbox.py'`, after changing report output or markers. Never remove run id, UTC time or hash from a report to satisfy a substring test.

Status: closed.


## 2026-12-31 - CodeQL flagged the free report write as clear-text secret storage (K-189) - pre-push-audit

Seen: 2026-12-31

Symptom: PR #328 failed the CodeQL check with one high alert at `scripts/free_owner_run.py:535`: "Clear-text storage of sensitive information" (rule `py/clear-text-storage-sensitive-data`).

Cause (K-189): `write_free_report` wrote text rendered from the full `analyze_checkout` result object. That object also carries inventory and defusion data with names and fields CodeQL treats as sensitive (for example `secret_shaped_strings`), so the report write looked like it could store a secret in clear text even though the report never prints those fields.

Evidence: CodeQL alert 21 on PR #328 commit `9a9fb81c`: path `scripts/free_owner_run.py`, line 535, "This expression stores sensitive data (secret) as clear text." The free report only renders title, where, why_cost, first_step, hostile and level fields, never inventory or secret hits.

Fixed by: added `report_payload` in `scripts/free_owner_run.py` to copy only the plain report fields with bounded values and a JSON round trip, and `write_free_report` now renders that plain payload instead of the full room result. The report still shows every finding and still says PASS or FAIL.

Did not work: ignoring the CodeQL alert or dismissing it would leave a high security alert on the new free path; passing the full room result to the report writer keeps the false positive and a wider data path than the report needs.

Guard: manual - `tests/test_free_owner_run.py` checks the full report, PASS/FAIL result, no cut-down list, no leaked detail and no repository code in the report or record; no P rule was added.

Prevention (K-189): never pass a full room result object into a report writer or record writer. Build a small report payload with only the visible report fields, bound each value, and keep inventory, evidence and secret-shaped fields out of the path. Run `python3 -m unittest discover -s tests -p 'test_free_owner_run.py'` and wait for the CodeQL check on the PR after changing report writing.

Status: closed.

## 2026-12-31 - new free run workflow failed the permissions ratchet snapshot (K-190) - pre-push-audit

Seen: 2026-12-31

Symptom: PR #328 failed the `permissions audit` check job `Audit workflow permissions in every contract repo` step `Ratchet this repository on pull requests` because `.github/workflows/free-owner-run.yml` added `widened job: job free-run widens contents to write`.

Cause (K-190): the new manual workflow needs `contents: write` on its job so it can commit the append-only free run record to `main`, and every write job in this repository is listed in the reviewed `data/permissions-audit.json` snapshot. The snapshot was not updated with the new reviewed finding.

Evidence: failed run 52934196555, job 163884153870, log line `| KingVacua/pre-push-audit | .github/workflows/free-owner-run.yml | free owner run | {} | free-run=contents: write | widened job: job free-run widens contents to write |`.

Fixed by: ran `python3 scripts/permissions_audit.py --repo KingVacua/pre-push-audit --checkout . --check-repo --snapshot data/permissions-audit.json --write-snapshot` and committed the single added `free-owner-run.yml` finding to the snapshot. No other workflow changed and no existing finding was removed or weakened.

Did not work: removing `contents: write` would stop the workflow from recording the free run and break the gate record; changing the ratchet to ignore new workflows would weaken the check.

Guard: P73 (`scripts/check_job_permissions.py`) and the permissions audit ratchet in `.github/workflows/permissions-audit.yml`.

Prevention (K-190): when a new workflow needs a write permission, update the reviewed `data/permissions-audit.json` snapshot with the exact new finding and commit only that entry in the same PR. Run `python3 scripts/permissions_audit.py --repo KingVacua/pre-push-audit --checkout . --check-repo --snapshot data/permissions-audit.json` after adding or changing any workflow permissions.

Status: closed.

## 2026-12-31 - stale open pull request patch conflict kept pr preflight red on main (K-191) - pre-push-audit

Seen: 2026-12-31

Symptom: `pr preflight` run `52933017291` on main head `63c87fa5` and its 09:13 rerun printed `Scan error: conflict: KingVacua/vacua-site#205 changed file `scripts/access_check.py` does not apply cleanly to current main: error: scripts/access_check.py: patch does not apply`, then `PR preflight: 1 repositories could not all be checked; not marked clean.` and exited 2. Run `52890134493` on main head `cdd1602f` and its rerun printed the same line. Every 6-hour and manual run stayed red while the stale open pull request remained open.

Cause (K-191): the all-repositories scan treated a pull request patch conflict as a repository scan error, the same class as an API failure or checker crash. `KingVacua/vacua-site#205` is an open pull request against an older base; `scripts/access_check.py` and other files changed on main since that base, so the GitHub files API patch no longer applies and a trial merge also conflicts. That conflict is the pull request's state, not a failure to read the repository, so it must appear in the owner issue as a finding row for that PR (link, last-seen day, conflict line) and exit 1. An API failure or checker error still exits 2 and keeps main red. Possible causes checked: (1) an API failure or rate limit (no `api error` line in either log; issue update succeeded); (2) a canonical checker crash or a new finding (no checker traceback or finding line; exit 2 came from the one scan error); (3) a stale open PR patch that does not apply to current main (both logs name the same PR, file and `patch does not apply` across two different main heads, and a local `git merge-tree` of `vacua-site` main with PR #205 head shows conflicts). Evidence picks (3).

Evidence: run `52890134493` attempt 2 job `163767272954` and run `52933017291` attempt 2 job `163895672204` logs, both with `Scan error: conflict: KingVacua/vacua-site#205 changed file `scripts/access_check.py` does not apply cleanly to current main: error: scripts/access_check.py: patch does not apply`; the 09:13 rerun failed in 83 seconds with the same line. `tests/test_pr_preflight.py` previously had no conflict fixture or test.

Fixed by: `scripts/pr_preflight.py` now catches `PreflightConflictError` in `scan_all_open` and records one finding row for that PR with its title, link, last-seen UTC day and `conflict: changed file ...` line, so the scan exits 1 and the workflow records the finding in the owner issue and stays green. API and checker errors still go to `Scan errors`, keep prior rows and exit 2. Added `test_all_repos_patch_conflict_is_a_finding_not_a_scan_error` and updated `docs/OPERATIONS.md` and `docs/SERVICE-RUNBOOK.md` to match. No check was weakened; the conflicted PR is still never marked clean.

Did not work: rerunning the workflow produced the same conflict on every attempt; treating the conflict as a scan error can never make main green until another repository's PR is fixed; ignoring or skipping the conflicted PR would hide an open pull request that cannot be checked.

Guard: manual - `tests/test_pr_preflight.py` checks that an all-repositories patch conflict appears as a finding row with the PR link, exits 1, does not print `Scan error`, does not mark the repository clean, and still updates the one owner issue; no P rule was added.

Prevention (K-191): record an open pull request patch conflict as an owner-issue finding row with the PR link and last-seen UTC day and let the scan exit 1; reserve exit 2 for API and checker errors that stop a repository from being read. Never skip, hide or mark clean a conflicted PR, and do not edit another repository to clear it. When a conflict row appears, rebase or close the stale PR. Run `python3 -m unittest tests.test_pr_preflight tests.test_github_request` after changing `scripts/pr_preflight.py`.

Status: closed.

## 2026-12-31 - free owner run workflow failed process guard after merge (K-192) - pre-push-audit

Seen: 2026-12-31

Symptom: PR #329 check `workflow checker` job `process-guard` failed with `KingVacua/pre-push-audit: pushes to protected branch main: .github/workflows/free-owner-run.yml` and `process guard: 1 finding(s) in 1 of 18 repos.`

Cause (K-192): the free owner run workflow commits its append-only record to `main`, and `scripts/process_guard.py` rule 4 only allowed the six known customer-report writers. The free owner path was added without adding its workflow to the reviewed writer list, so the guard flagged it on the first pull request after merge.

Evidence: failed run `52942798204` job `163912936856` log line `KingVacua/pre-push-audit: pushes to protected branch main: .github/workflows/free-owner-run.yml`; the same job was skipped on the push run and on the earlier PR #328 run because main did not have the workflow at that time.

Fixed by: added `free-owner-run.yml` to `KNOWN_CUSTOMER_WRITERS` in `scripts/process_guard.py` and to the rule 4 docstring, and added `test_known_free_owner_writer_push_to_main_is_allowed` in `tests/test_process_guard.py`. No workflow changed, no repository skipped and no finding rule weakened.

Did not work: removing the record commit from the workflow would break the append-only free run record; weakening rule 4 or skipping the repository would hide real protected-branch pushes.

Guard: P88 - `scripts/process_guard.py` and `tests/test_process_guard.py::ProcessGuardTest::test_known_free_owner_writer_push_to_main_is_allowed`.

Prevention (K-192): when a new workflow must commit to protected `main`, add it to `KNOWN_CUSTOMER_WRITERS` with a test in the same PR that adds the workflow, and run `python3 scripts/process_guard.py --organizer config/organizer.json` plus `python3 -m unittest tests.test_process_guard tests.test_guard_breaks` before merge. Never add a workflow to the list without a real record or report that must land on main.

Status: closed.

## 2026-12-31 - free owner quota could be reset by forks and refilled by one account (K-193) - pre-push-audit

Seen: 2026-12-31

Symptom: the 24-hour free run rule used the repository id, so a fork got a new id and a fresh free run, and one person could repeat that with many forks or many different repositories in one day. An empty repository also wrote no record line, so an empty-repository request did not count toward the daily cap.

Cause (K-193): the gate keyed its 24-hour check on the fork-local repository id, not on the upstream repository. It also had only one total daily cap and no cap per account, and the empty-repository path returned before `slot.finish` wrote a record line. A quota keyed on a mutable or fork-local value is easy to reset by forking or renaming, and a quota path that skips the record line is easy to bypass.

Evidence: `scripts/free_owner_run.py` before this change compared `record["repo_id"] == repo_id`, the gate took only `daily_cap`, `_check_limits` counted only all runs for the day, and the `FreeRunEmptyRepository` branch returned `None` as the record. PR #330 had set the 24-hour key to the fork-local repository id and left empty runs unrecorded.

Fixed by: added `resolve_repository_family` to follow the GitHub fork parent chain through `parent.full_name` to the non-fork upstream repository id and fail closed when the chain cannot be confirmed. New records store `family_id`, `family_repository` and `account`. The 24-hour check uses the family id and a fork refusal names the upstream repository. An allowed fork report says that the run counted against the upstream repository by its full name. Added `account_daily_cap`: 2 to `config/free-owner-run.json` and the per-account refusal names the limit. Empty repository runs now append a record line with the `no-commit` marker and count toward both caps. No existing cap or check was removed or weakened.

Did not work: keying on the fork name would let a rename reset the quota; keying on the fork id gives every fork a fresh slot; skipping the empty record line lets empty repositories bypass the cap; refusing only when the fork name matches would miss renamed forks.

Guard: manual - `tests/test_free_owner_run.py` covers fork after upstream refused, fork first then upstream refused, a renamed fork-of-a-fork matched through the parent chain, the fork report note, the per-account cap refusal with no report written, a different account still allowed, and the empty `no-commit` record counting toward the daily cap; no P rule was added.

Prevention (K-193): never key a shared quota on a fork-local or mutable value. Resolve the upstream family through the fork parent chain and store the family id on every record, including records with no commit, and keep a separate cap per account as well as the total daily cap. Test both fork orderings, a renamed fork chain, a different account, the refusal path with no report or record, and the empty-repository record. Run `python3 -m unittest tests.test_free_owner_run` after changing the gate.

Status: closed.

## 2026-12-31 - free owner daily caps reset at Minneapolis midnight (K-194) - pre-push-audit

Seen: 2026-12-31

Symptom: the free owner run counted only allowed runs in the current Minneapolis day, so a family or account at a daily cap could wait for 00:01 and get fresh runs. Gate refusals were not written to the record stream, so repeated farming attempts were invisible in `free-runs/audit.jsonl`.

Cause (K-194): the gate used only `daily_cap` and `account_daily_cap`, both keyed on the Minneapolis calendar date. A local-midnight reset makes a day cap easy to refill at 00:01. The gate raised `FreeRunRefused` without recording the attempt, so no record showed who was refused or why. A cap that resets at midnight and a refusal path that leaves no trace cannot show or stop a farming pattern.

Evidence: before this change `scripts/free_owner_run.py` had no `family_weekly_cap` or `account_weekly_cap`; `_check_limits` counted only `_local_date(when) == today`; `FreeRunGate.slot` raised without appending a record; and no summary script read refusal lines. PR #331 added the fork family and per-account daily cap but kept the midnight reset.

Fixed by: added `family_weekly_cap`: 15 and `account_weekly_cap`: 6 to `config/free-owner-run.json`, separate from the daily caps. `_check_limits` now counts allowed records whose exact UTC timestamp is inside the rolling 7-day window ending now (with the Minneapolis time beside it). A weekly refusal names the limit, the account or family, and when the oldest run in the window drops out. Gate refusals append a record line with `refused: true`, `result: refused`, `commit: not-run` and a short `reason_code` (`family_24h`, `daily_cap`, `account_daily_cap`, `family_weekly_cap`, `account_weekly_cap`) without writing a report. `verify_free_run_stream` verifies all lines while `verify_free_run_store` still returns allowed records only. Added `scripts/free_run_summary.py` for one line per Minneapolis day with allowed runs, refusals by reason and accounts over 3 refusals. The free owner workflow now commits the refusal line before failing. Existing checks and limits stay in force.

Did not work: keeping only the daily caps lets a 00:01 refill happen; counting all records including refusals would let a refusal consume a quota slot; using only the Minneapolis date string cannot make a rolling 7-day window; hiding refusals leaves no way to spot farming in the record stream.

Guard: manual - `tests/test_free_owner_run.py` covers the midnight reset blocked by the account weekly cap, the family weekly cap with its drop-out time, a run 7 days and 1 minute old not counting, a refusal with no report and a refused marker, and the summary counts matching the record file; no P rule was added.

Prevention (K-194): never guard a shared quota with a local calendar day alone. Count allowed records in a rolling window from the stored exact UTC timestamp and show Minneapolis time beside it, keep daily caps as well, append refusal lines with a marker and short reason code, and print a daily summary that counts allowed runs, refusals by reason and accounts over 3 refusals. Test the midnight reset, an old record outside the window, the no-report refusal path and the summary totals. Run `python3 -m unittest tests.test_free_owner_run` after changing the gate.

Status: closed.

## 2026-12-31 - free owner rolling caps could be gamed by duplicate, future, missing or forged record lines (K-195) - pre-push-audit

Seen: 2026-12-31

Symptom: the rolling weekly caps counted every allowed line without removing duplicates, ignored future UTC records because of the `when <= moment` filter, trusted any non-empty date string or skipped malformed date/time during refusal bookkeeping, and accepted a line with `result: refused` but no valid `refused: true` marker as an allowed run. A duplicate or future line could change a cap count, and a forged refusal marker could hide or add an allowed run.

Cause (K-195): the cap and summary code treated the record stream as trusted input after checking only its hash chain and field presence. It did not fold duplicate run lines, reject future or undated records, or validate that an allowed or refused result matched its marker and commit. A strict hash chain stops accidental edits but it does not stop bad records that are written with a valid chain.

Evidence: `_check_limits` looped over every record and dropped rows with `when > moment`; `_append_refusal` had `except ValueError: continue`; `verify_free_run_stream` accepted `result: refused` with no `refused` marker, and a summary on such a stream counted it as allowed. No break test covered midnight boundaries, duplicate ids, missing days, truncated lines, future or no-date records, or forged refusal markers.

Fixed by: `_unique_allowed` folds records by `run_id` and run fields and keeps the later time when duplicates differ, so one run counts once and cannot slip out of the window. `verify_free_run_stream` now rejects missing or invalid dates, bad UTC times, unknown refusal reasons, forged or missing refusal markers, and allowed lines with a bad result or commit marker. `_check_limits` refuses a future UTC record with `bad_record_time` instead of dropping it, while an in-window UTC time still counts even with a future date label. `_append_refusal` no longer skips bad times. The summary derives each day from the exact UTC time, counts allowed runs once, and reports refused lines separately. All daily caps (10 / 2), weekly caps (15 / 6), timeouts and other workflows stay unchanged. `RollingWindowBreakTests` in `tests/test_free_owner_run.py` covers the midnight boundary, duplicate runs and run ids, a four-day gap, truncated and broken chain lines, future and no-date records, and refusal-marker forging.

Did not work: keeping a simple seen set of the first record could let a duplicate with an older timestamp move out of the window; counting every line let duplicate writes inflate or distort caps; skipping `when > moment` let a future record disappear; accepting `result: refused` without the marker counted a refusal as allowed; catching bad times silently lowered the count.

Guard: manual - `tests/test_free_owner_run.py::RollingWindowBreakTests` has seven break tests that print refusal or counted outcomes; no P rule was added.

Prevention (K-195): treat the free run record stream as untrusted input on every read. Deduplicate allowed runs by run id and run fields, keep the later timestamp for conflicting duplicates, reject future UTC times and undated or malformed lines with explicit errors, validate the refusal marker against result and commit, and never skip a broken line or bad timestamp when counting. Test midnight boundaries, duplicates, missing days, truncated or broken chain lines, future and no-date records, and forged refusal markers after changing the gate.

Status: closed.

## 2026-12-31 - free run cap numbers in docs could drift from config (K-196) - pre-push-audit

Seen: 2026-12-31

Symptom: the cap numbers written in README.md, docs/OPERATIONS.md, docs/SERVICE-RUNBOOK.md, docs/free-owner-run.md and tests/test_free_owner_run.py could change independently of config/free-owner-run.json. A doc or test could quote a stale cap while the gate used a different limit, and every existing check still passed.

Cause (K-196): the free run cap values had several copies in docs, source defaults and tests, but no checker compared those numbers with the source of truth in config/free-owner-run.json. A change to the config or to one doc line could leave another place behind in silence.

Evidence: config/free-owner-run.json is the only file `scripts/free_owner_run.py` loads for `daily_cap`, `account_daily_cap`, `family_weekly_cap` and `account_weekly_cap`; before this change no check read the cap numbers in the docs, source defaults or `tests/test_free_owner_run.py` against that file. `scripts/check_caps_drift.py` reported 0 findings on the current tree.

Fixed by: added `scripts/check_caps_drift.py` (rule P117) with `tests/test_caps_drift.py`. It reads `config/free-owner-run.json` and fails a stale cap number in current docs, source comments, source defaults or cap assertions in `tests/test_free_owner_run.py`, naming the file, line, cap name, doc value and real value. It skips examples, placeholders and historical lines that quote a merged head or an old run, and a missing config file exits 1 with one plain line naming `config/free-owner-run.json`. Wired P117 into `scripts/check_all.py`, `scripts/knowledge_check.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml`; updated README, docs/OPERATIONS.md, docs/SERVICE-RUNBOOK.md, docs/free-owner-run.md and the guard-break report; regenerated docs/RUNBOOK.md and reports/no-automated-guard.md. No config value, code cap or existing check changed.

Did not work: relying on review of docs and tests alone cannot see a stale number when only one place changes; skipping the docs or tests in the checker would hide the drift; matching every number near the word cap would flag reason-code lists, examples and old run notes.

Guard: P117 - `scripts/check_caps_drift.py` reads `config/free-owner-run.json` and fails a stale cap number in current docs, source comments, source defaults or cap assertions in `tests/test_free_owner_run.py`, naming the file, line, cap name, doc value and real value; it skips examples, placeholders and historical lines and exits 1 with a plain line naming the config file when it is missing. `tests/test_caps_drift.py::CapsDriftP117Test` proves the stale doc, stale test assertion, missing config, historical skip, correct file and `check_all` wiring cases.

Prevention (K-196): keep only config/free-owner-run.json as the source of truth for free run caps. Put each cap name beside its number in docs and tests, do not restate caps without the name, skip historical run notes and code examples in the checker, and run `python3 scripts/check_caps_drift.py . --repo-name KingVacua/pre-push-audit` after changing config/free-owner-run.json, a cap doc line, a source default or `tests/test_free_owner_run.py`.

Status: closed.

## 2026-12-31 - a workflow file could land dead or silently broken (K-197) - pre-push-audit

Seen: 2026-12-31

Symptom: a workflow file in `.github/workflows/` could be committed with bad YAML, no usable `on:` trigger, an impossible or misspelled cron, a missing local reusable workflow or local action, a bad reusable workflow input, an undefined `needs:` job or output reference, or an empty permissions block on a job that pushes, comments or dispatches. The file looked present in review but no job could ever run or do its write step, and existing checks did not all report those faults together as one plain finding.

Cause (K-197): every existing checker looked at one concern or one shape of workflow, so faults that make a whole workflow dead or silently non-working fell through the gaps between P43 YAML checks, P38 argument checks, P79 permission checks, schedule freshness and the other guards. There was no single read-only check over all workflow files and the local files they point at.

Evidence: before this change, `scripts/check_workflow_yaml.py` parsed workflows and checked structure but did not fail a missing/ignored trigger, impossible cron, missing local reusable workflow/action path, bad reusable input list, undefined `needs:` output or empty permissions on a write step. The repo has 32 workflow files; `scripts/check_workflow_liveness.py` reported 0 findings and 0 warnings on the current tree.

Fixed by: added `scripts/check_workflow_liveness.py` (rule P118) with `tests/test_workflow_liveness.py` and fixtures under `tests/fixtures/workflow_liveness/`. It reads every workflow file in `.github/workflows/` without network or writes and fails: YAML parse errors; missing, empty or unknown `on:` triggers, schedule children other than `cron`, and cron values that are not five-field strings; out-of-range cron fields, impossible month/day combinations such as `0 0 31 2 *`, and past once schedules tracked with `# Once: YYYY-MM-DD` or `config/once-schedules.json`; missing local reusable workflow paths and local action directories without `action.yml`; undeclared or missing required reusable workflow inputs read from the called file's `on.workflow_call.inputs`; undefined `needs:` jobs and output references; and present but empty top-level or job permissions blocks on jobs that push, comment or dispatch. A runner label used nowhere else in the repository that is within edit distance 2 of a real GitHub runner label prints a separate `WARNING:` line and never fails. The CLI accepts `--check`; `check_findings` returns findings for `scripts/check_all.py`, and `check_report` keeps warnings separate. Wired P118 into `scripts/check_all.py`, `scripts/knowledge_check.py` and `.github/workflows/pre-push-audit.yml`; `.github/workflows/check-workflows.yml` runs it through `check_all.py` without adding a 41st step to its already over-15 `check` job. Updated README, docs/OPERATIONS.md, docs/SERVICE-RUNBOOK.md and the guard-break report; regenerated docs/RUNBOOK.md. No existing check was weakened and no other repository's workflows were changed.

Did not work: relying on review or one checker per concern let a workflow with no trigger, an ignored schedule key, a missing local action file or an empty permissions block merge while every existing gate still passed; making runner label typos fail would block legitimate custom labels.

Guard: P118 - `scripts/check_workflow_liveness.py` reads every workflow file in `.github/workflows/` read-only and offline, fails the eight dead-workflow fault classes with file, line, workflow and reason, and reports a lone close runner label typo as a separate warning without failing. `tests/test_workflow_liveness.py::WorkflowLivenessP118Test` proves the good fixture, the unusual legal cron fixture, one failing fixture per fault, the warning-only case, `--check`, `check_all` wiring and the clean current repository.

Prevention (K-197): after adding or changing a workflow file, run `python3 scripts/check_workflow_liveness.py . --repo-name KingVacua/pre-push-audit --check`. Keep `on:` triggers spelled as GitHub event names, use five-field cron strings that match a real calendar date, make local reusable workflow paths and local action `action.yml` files exist in the same change, declare every reusable input and supply required ones, define every `needs:` job and output a step names, and give a job that pushes, comments or dispatches a non-empty permissions block with the scope it needs. Fix runner label typos; do not make the warning fail.

Status: closed.

## 2026-12-31 - P118 treated a legal empty workflow_call trigger as a missing trigger (K-198) - pre-push-audit

Seen: 2026-12-31

Symptom: the P118 liveness survey of 15 public KingVacua repositories reported three dead-workflow findings in KingVacua/VacuaInterval. Each called a local reusable workflow whose `on:` block contained a bare `workflow_call:` key. The checker said the reusable workflow had no `on.workflow_call` trigger, but GitHub accepts the bare key and the workflows are live.

Cause (K-198): `_check_reusable_inputs` read `on.get("workflow_call")` and treated `None` as meaning the key was absent. The YAML reader represents a bare `workflow_call:` trigger as the key with a null value, so a valid trigger was reported as missing. Testing the value instead of the key's presence made the checker cry wolf on real reusable workflows.

Evidence: `check_workflow_liveness.py` reported `KingVacua/VacuaInterval/.github/workflows/book-vacua-review-watch.yml:14`, `book-vacua-storyflow-tests.yml:29` and `book-vacua-storyflow-tests.yml:32` as `has no on.workflow_call trigger`; all three callee files contain `workflow_call:`. PR #336 changed the check to test key presence and added a temporary regression test; this survey re-ran the checker on all 15 repositories and found 0 findings after that fix. The full raw output and row per repository are in `reports/workflow-liveness-2026-12-31/SUMMARY.md`.

Fixed by: PR #336 changed `_check_reusable_inputs` to test `"workflow_call" in on` and to treat a null `workflow_call` value as an empty mapping with no inputs. This change adds the legal pattern as fixture `tests/fixtures/workflow_liveness/workflow_call_empty_trigger/` (caller plus callee with bare `workflow_call:`) and updates `tests/test_workflow_liveness.py::WorkflowLivenessP118Test.test_empty_workflow_call_trigger_is_valid` to assert 2 workflows and 0 findings. The survey report adds raw outputs and `SUMMARY.md`; no repository other than pre-push-audit was edited and no check was weakened.

Did not work: checking only `call_cfg is None` treats a present null trigger as absent; adding only a temporary test leaves no fixture for future readers and lets the legal pattern regress.

Guard: P118 - `tests/fixtures/workflow_liveness/workflow_call_empty_trigger/` and `tests/test_workflow_liveness.py::WorkflowLivenessP118Test.test_empty_workflow_call_trigger_is_valid` lock the legal bare `workflow_call:` trigger; the existing fault fixture `missing_local_workflow` and reusable input tests still prove missing triggers and bad inputs fail.

Prevention (K-198): when checking a YAML trigger or mapping key, test whether the key exists before reading its value; a key with a null value is present, not absent. Keep a fixture for every legal pattern that caused a false positive and rerun `python3 scripts/check_workflow_liveness.py . --repo-name KingVacua/pre-push-audit --check` plus the survey after changing trigger parsing.

Status: closed.

## 2026-12-31 - generated CI fix data drifted from the knowledge note (K-199) - vacua-site, pre-push-audit

Seen: 2026-12-31

Symptom: `KingVacua/vacua-site` main was red for hours. `app/data/ci_fixes.json` and `app/data/ci_fixes_state.json` held 168 entries and 168 `rule_ids` after PR #229 added rule K-173 to the knowledge note, so the generated data no longer matched the note. Nothing failed until the audit ran.

Cause (K-199): the generated fix data is a mirror of `app/data/ci-causes.md` (the repo's copy of the knowledge note; canonical path `plans/knowledge/ci-causes.md`), but no blocking check compared the note's rule ids, numbering and titles with both generated files before the audit step. The note could gain a rule while the generated JSON and state stayed at the older count, and the mismatch stayed silent until a later check read the data.

Evidence: before this change `KingVacua/pre-push-audit` had no `scripts/check_generated_drift.py`, no P119 rule and no fixture for missing entries, extra entries, duplicate ids, numbering gaps or title mismatches. The vacua-site break was a new K-173 in the note with only 168 ids in the generated files; current vacua-site main `00999d0` has 169 rules in the note and both files, and the new check reports 0 findings there and 0 findings on pre-push-audit main. `scripts/check_generated_drift.py` reports the source, rule range K-1..K-198 on pre-push-audit (K-1..K-173 on vacua-site), the compared pairs and the live-data snapshots it cannot check automatically.

Fixed by: added `scripts/check_generated_drift.py` (rule P119) with `tests/test_generated_drift.py` and fixtures under `tests/fixtures/generated_drift/`. It reads `plans/knowledge/ci-causes.md` (or `app/data/ci-causes.md` where that is the note), parses every rule id from K-1 to the newest, and compares `app/data/ci_fixes.json`, `app/data/ci_fixes_state.json` and `docs/RUNBOOK.md` when present. Each missing entry, extra entry, duplicate id, numbering gap (reserved K numbers are skipped) and mismatched title is its own finding naming the id with K-199. The report prints the source, rule range, compared pairs and pairs it cannot check automatically because they come from live GitHub data or an append-only ledger. Wired P119 into `scripts/check_all.py`, `scripts/knowledge_check.py`, `README.md`, `docs/OPERATIONS.md`, `docs/SERVICE-RUNBOOK.md`, `reports/guard-breaks-2026-12-17.md` and `.github/workflows/pre-push-audit.yml` as a blocking step before `Run audit gates`; `.github/workflows/check-workflows.yml` runs it through `check_all.py` on every contract checkout. No existing check was weakened and no other repository's workflow was edited.

Did not work: relying on the audit run to discover generated data drift after the note changes; comparing only counts hides a replaced id or changed title; treating reserved K numbers as gaps would cry wolf on the valid K-5, K-6, K-84 and K-85 slots; checking only pre-push-audit's own files would miss the vacua-site shaped `app/data/ci-causes.md` note.

Guard: P119 - `scripts/check_generated_drift.py` and `tests/test_generated_drift.py::GeneratedDriftP119Test` prove the clean fixture, a missing entry, a missing state rule, an extra entry, a duplicate id, a numbering gap, a JSON title mismatch, a RUNBOOK title mismatch, generator title transforms and `check_all` wiring; `tests/fixtures/generated_drift/` holds one fixture per case.

Prevention (K-199): after changing the knowledge note or any generated CI fix data, run `python3 scripts/check_generated_drift.py . --repo-name KingVacua/pre-push-audit --check` and regenerate `app/data/ci_fixes.json`, `app/data/ci_fixes_state.json` and `docs/RUNBOOK.md` in the same change. Keep the rule ids, numbering and titles in the note and every mirror in step; run the check before the audit gates, never edit it to skip a missing rule, and report which generated pairs are covered and which live-data snapshots cannot be checked automatically.

Status: closed.

## 2027-01-01 - new-year rollover broke a test that asserted a literal year (K-200) - pre-push-audit

Seen: 2027-01-01

Symptom: the keepalive hardening test passed every run in 2026, then failed on the first run of 2027 after the clock rolled over from 2026 to 2027.

Status: closed.

Cause (K-200): `tests/test_keeper_hardening.py` asserted the literal year `"2026-"` against `.github/keepalive.md`, a line written by `scripts/self_check.py` from the current UTC date. The assertion matched every day of 2026 and could not match on the first run of 2027. No test may assert a hardcoded year, month or date string that production code derives from the clock; the test must derive the expected value from the same clock rule or inject a fixed clock, and where a fixture really needs a fixed date, pin the clock in the test instead of the text.

Evidence: before the fix `tests/test_keeper_hardening.py` line 246 had `self.assertIn("2026-", handle.read())` after calling `self_check.main` keepalive, while `scripts/self_check.py` writes the line from `now.strftime("%Y-%m-%d")` with `now = now or dt.datetime.now(dt.timezone.utc)`. The merged fix in `f697f89468e1833023a7cd142bd6640dc92ae674` derives the expected prefix from the same UTC clock, `self.assertIn(dt.datetime.now(dt.timezone.utc).strftime("%Y-"), handle.read())`. A scan of every Python test in the 18 contract repositories found no other live same-pattern violation; the fixed keepalive assertion was the only violation. `scripts/check_date_rollover_guard.py` reports 0 findings on `KingVacua/pre-push-audit` and on all 18 contract repositories, the violating fixture fails P120 and the derived and pinned fixtures pass, and the `--clock-rollover` check passes at `2027-12-31 23:59 UTC` and at `2028-01-01 00:01 UTC`.

Fixed by: recorded K-200 and added `scripts/check_date_rollover_guard.py` (rule P120) with `tests/test_date_rollover_guard.py` and fixtures under `tests/fixtures/date_rollover_guard/`. The guard reads every Python test file and every production Python module that both calls the clock and formats a date. It fails when a test references that production code, asserts a literal 4-digit year or ISO date, and does not pin the clock, pass a fixed date argument, or carry a reviewed `# P120 allowed: <reason>` marker; a marker with no reason fails too. The `--clock-rollover` flag runs the affected keepalive test with the clock frozen at `2027-12-31 23:59 UTC` and at `2028-01-01 00:01 UTC` and prints one line for each check that passed. Wired P120 into `scripts/check_all.py`, `scripts/knowledge_check.py`, `README.md`, `docs/OPERATIONS.md`, `docs/SERVICE-RUNBOOK.md`, `reports/guard-breaks-2026-12-17.md`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml`; no other repository needed a test edit and no existing check was weakened.

Did not work: keeping the literal year, accepting any date in the assertion, or waiting for the next New Year run to notice the rollover; the test still failed on the first run of the new year. Checking only the changed repository would also miss the same pattern elsewhere, so the guard scans every Python test in a checkout and `check_all.py` runs it on every contract repository.

Guard: P120 - `scripts/check_date_rollover_guard.py` and `tests/test_date_rollover_guard.py::DateRolloverP120Test` prove a violating literal-year fixture fails, a derived expected value and a pinned-clock fixture pass, the reverted keepalive literal-year assertion fails, a marker without a reason fails, the CLI exits 1 on a violation and 0 on a derived value, the two frozen-clock rollover checks print their pass lines, and `check_all.py`, `knowledge_check.py`, the README and both workflows are wired. `tests/fixtures/date_rollover_guard/` holds the violating, derived and pinned fixtures.

Prevention (K-200): no test may assert a hardcoded year, month or date string that production code derives from the clock. Derive the expected value in the test from the same clock rule, or inject or pin a fixed clock; where a fixture really needs a fixed date, pin the clock in the test instead of the text. After changing a test or date output, run `python3 scripts/check_date_rollover_guard.py . --repo-name KingVacua/pre-push-audit --clock-rollover`; keep P120 in `scripts/check_all.py` and the blocking workflow steps, use `# P120 allowed: <reason>` only for a reviewed fixed fixture, and never loosen the assertion.

Status: closed.

## 2027-01-01 - customer trial turned valid workflow YAML into Medium findings (K-201) - pre-push-audit

Seen: 2027-01-01

Symptom: the monthly `customer-trial` workflow failed on main run `53157434781` at commit `d654f5ed8990a9810085cb9133891d15daa5d847`. The step `Run the customer scan trial` printed `Trial failed: 7 repositories got worse.` The public workflow log names seven repositories with count changes (`home-assistant/core`, `lodash/lodash`, `microsoft/vscode`, `pallets/flask`, `psf/requests`, `pytest-dev/pytest`, `python/cpython`) but does not print finding titles.

Cause (K-201): the strict YAML reader in `scripts/workflow_text.py` rejected valid YAML forms used by public repositories: inline flow maps with quoted values (`- {python: '3.15'}`), flow lists split over several lines, plain scalar continuation lines, a plain scalar under an empty `run:` key, and a block scalar with an anchor (`run: &name |`). `scripts/customer_scan.py` calls `check_workflow_state.check_findings`, which uses the strict reader. `_state_finding` did not recognise the reader's `workflow cannot be parsed` message and fell back to the Medium finding `Workflow state needs attention`. Five of the seven repositories had unchanged or valid workflows and gained only that false Medium finding. The remaining two had real new High findings from upstream workflow changes: `home-assistant/core/.github/workflows/agentic-approval.yml:63` uses `actions/checkout@v7.0.1` and `python/cpython/.github/workflows/reusable-macos.yml:72,90` uses `actions/cache/restore@v6.1.0` and `actions/cache/save@v6.1.0`.

Evidence: run `53157434781`, job `164610117705`, step `Run the customer scan trial`. The log shows `Trial failed: 7 repositories got worse.` followed by `Process completed with exit code 1.` A fresh scan with the current workflow files reproduced the error on 10 files: `home-assistant/core` `ci.yaml`, `python/cpython` `build.yml`, `mypy.yml`, `reusable-install.yml`, `microsoft/vscode` `chat-perf.yml`, `copilot-setup-steps.yml`, `lodash/lodash` `ci-node.yml`, `pallets/flask` `tests.yaml`, `psf/requests` `run-tests.yml`, and `pytest-dev/pytest` `test.yml`. After the parser fix all 10 files parse under strict mode; `microsoft/vscode`, `lodash/lodash`, `pallets/flask`, `psf/requests`, `pytest-dev/pytest` and `expressjs/express` match their accepted counts. `home-assistant/core` still has one real new High finding and `python/cpython` has two real new High findings; their baseline was not changed.

Fixed by: extended `scripts/workflow_text.py` to parse inline flow mappings, multi-line flow collections, plain scalar continuations, indented plain scalars after an empty key, and anchored block scalars, while keeping strict rejection of unclosed flows and bad quoted scalars. Added regression tests in `tests/test_workflow_yaml.py` and `tests/test_customer_scan.py`. Restored findings stay as strict as before: no rule was dropped, no repository skipped, no baseline lowered or auto-updated.

Did not work: treating the parser error as a Medium finding made unchanged repositories fail; skipping parse failures or lowering the `Workflow state needs attention` fallback would weaken the scan; changing the baseline would hide the two real upstream High findings; a non-strict parse would accept malformed YAML.

Guard: P124 - `scripts/check_customer_yaml_guard.py` locks the strict reader valid flow-map, multi-line flow-list, scalar-continuation, empty-key scalar and anchor-block support, keeps invalid quoted and flow YAML rejected, requires `load_yaml(..., strict=True)` in `check_workflow_state.py`, and keeps the customer scan on `check_workflow_state.check_findings` with the Medium fallback (`tests/test_customer_yaml_guard.py`, including break tests on the real `workflow_text.py`, `check_workflow_state.py` and `customer_scan.py`). `tests/test_workflow_yaml.py` and `tests/test_customer_scan.py` still lock the valid and invalid forms.

Prevention (K-201): add a strict-parser test case for every valid YAML form seen in a real workflow before treating a parse error as a repository finding. Keep invalid forms rejected, keep findings strict, and never update a baseline to hide a real finding.

Status: closed.

## 2027-01-01 - owner dues billed a KingVacua demo repository (K-202) - pre-push-audit

Seen: 2027-01-01

Symptom: the monthly owner dues issue #346 `Collect $19.77 from each customer for 2027-01` billed `customers/KingVacua-pre-push-audit/` and claimed 2026-12 arrears for Jermont's own demo repository.

Status: closed.

Cause (K-202): `scripts/owner_dues.py` `list_customers` skipped only dotfiles, unsafe names, symlinks and folders whose name starts with `EXAMPLE-` through `customer_status.is_example_folder`. It never checked the repository owner or a demo marker in `customers/index.json`, so the demo folder `customers/KingVacua-pre-push-audit` (repository `KingVacua/pre-push-audit`, added 2026-12-16) was treated as a billable outside customer and its earlier report produced a 2026-12 arrears line too.

Evidence: issue #346 opened 2027-01-01T16:04:26Z by github-actions[bot] has label marker `owner-dues:2027-01`, body `Customers: 1.`, `Total due: $19.77 for 2027-01.`, the line `- customers/KingVacua-pre-push-audit/ - $19.77 a month.` and `- customers/KingVacua-pre-push-audit/: owes for earlier months 2026-12; total owed $19.77.` `customers/index.json` held the entry `KingVacua-pre-push-audit` with repository `KingVacua/pre-push-audit` and state `ready to send`; `customers/EXAMPLE-owner-repo` also existed. Before this fix `list_customers` had only the `customer_status.is_example_folder(name)` skip and no owner or index check. The hand-run of `owner_dues.py` after the fix skips the own-repo and EXAMPLE folders and opens no issue.

Fixed by: `scripts/owner_dues.py` now skips any folder whose repository owner is KingVacua (read from the customer README, the index entry, or the folder name prefix), any folder marked `"demo": true` in `customers/index.json`, and any `EXAMPLE-` folder. Every dues issue body states `Skipped entries: N (demo or own-repo, not billed).`; the no-customer output names the skipped count too. Real outside customers bill, total and price exactly as before. `customers/index.json` marks `KingVacua-pre-push-audit` with `"demo": true` without deleting the folder, and `scripts/add_customer_from_request.py` keeps the marker on an index refresh. Added tests in `tests/test_owner_dues.py` and a real-process break test in `tests/test_money_breaks.py`; no price, money handling or baseline changed.

Did not work: deleting the demo folder would lose its history and it could be added again; changing only issue #346 would let the next monthly run bill it again; a folder-name-only check missed the repository owner and a demo marker in the index; skipping real customers or lowering the price was not allowed.

Guard: P123 - `scripts/check_owner_dues_billing_guard.py` reads `scripts/owner_dues.py`, `scripts/add_customer_from_request.py` and `customers/index.json` and fails the missing KingVacua owner skip, demo or example skip, missing skipped count, dropped demo marker or unmarked KingVacua index entry with file, line and K-206 (`tests/test_owner_dues_billing_guard.py`, including break tests on the real `owner_dues.py`, `add_customer_from_request.py` and `customers/index.json`). `tests/test_owner_dues.py` and `tests/test_money_breaks.py` still lock outside billing, own-repo skip, demo skip, skipped count and marker preservation.

Prevention (K-202): never derive billable customers from folder names alone. Skip every folder whose repository owner is KingVacua or that is marked demo or example in `customers/index.json`, keep real outside customers unchanged, print the skipped count on every dues issue body so a demo can never look like a paying customer, and preserve the marker when the index is refreshed. Test outside billing, own-repo skip, demo skip, skipped count and a break test that fails if an own-repo entry bills before merging a money script change. Run `python3 scripts/check_owner_dues_billing_guard.py . --repo-name KingVacua/pre-push-audit` before merging any owner dues, demo marker or customer index change.

## 2027-01-01 - money paths still used the old folder filter and closed month allowed a second dues issue (K-203) - pre-push-audit

Seen: 2027-01-01

Symptom: after the dues fix, other money paths could still produce reports, payment lines, issues or findings for demo or own-repo folders, and closing a month issue allowed a second dues issue for the same month.

Status: closed.

Cause (K-203): the folder rule lived only in `owner_dues.py`, while `customers_watch.py`, `customer_dispatch.py`, `payment_ledger.py`, `customer_cancel.py`, `operations_check.py`, `customer_status.py`, `ecosystem_report.py`, `new_customer_issue.py` and `first_report.py` kept their own `EXAMPLE-` filter or did not check the demo marker in `customers/index.json`. `owner_dues.find_existing_issue` ignored closed issues, so a closed `owner-dues:<month>` marker did not block a second dues issue for the same month.

Evidence: before this change `customers_watch.watch_customers` and `customer_dispatch.monthly_pass` called `customer_status.load_customers` and dropped only `EXAMPLE-` folders, so demo and own-repo folders received monthly reports and `$19.77 due` mail lines; `payment_ledger.scan_ledgers` and `customer_cancel.scan_cancels` flagged demo and own-repo ledgers and cancel files; `owner_dues.customer_problems` inspected skipped folders; `new_customer_issue` and `first_report` could open or write a price line for own-repo or demo folders; `operations_check.check_customer_mail` used the old filter. `owner_dues.find_existing_issue` skipped `state == closed`, so a closed month issue let another `owner-dues:<month>` issue open. Tests in `tests/test_money_hardening.py::SkippedFolderMoneyPathTest` now prove own-repo and demo folders never reach dues, money summary, money watchdog, money status, watch, dispatch, payment ledger, cancel scan, record payment, new-customer issue or first report, while `acme-widgets` still does; `tests/test_owner_dues.py` and `tests/test_money_breaks.py` prove one dues issue per month with the same marker, including a closed issue.

Fixed by: kept one shared filter in `scripts/owner_dues.py` (`_is_skipped`, `is_skipped_folder`, `skipped_folders`, `list_customers`) and switched every money path to it: `payment_ledger.py`, `customer_cancel.py`, `customers_watch.py`, `customer_dispatch.py`, `new_customer_issue.py`, `first_report.py`, `operations_check.py`, `customer_status.py` and `ecosystem_report.py`; `owner_dues.customer_problems` now checks only real customers. `owner_dues.find_existing_issue` now treats an open or closed marker issue as the month's existing issue. No price, money figure, real customer invoice or baseline changed.

Did not work: filtering only by `EXAMPLE-` missed own-repo and demo folders; keeping separate filters in each script let new money paths drift; checking only open issues let a closed month issue be duplicated; deleting demo folders or changing prices was not allowed.

Guard: P121 and P122 - `scripts/check_money_filter_guard.py` scans every customer and money script and fails a copied skip or `EXAMPLE-` rule with file, line and K-204 (`tests/test_money_filter_guard.py`, including a break test on `money_summary.py`); `scripts/check_owner_dues_issue_guard.py` reads `scripts/owner_dues.py` and fails a state filter in `find_existing_issue` or a `list_issues` query that is not `state=all` with file, line and K-205 (`tests/test_owner_dues_issue_guard.py`, including a break test on the real `owner_dues.py`). `tests/test_owner_dues.py` and `tests/test_money_breaks.py` still lock the same-month marker and closed issue block.

Prevention (K-203): keep the billable-folder rule in one helper in `owner_dues.py` and call it from every money, invoice, report, ledger, cancel and onboarding path. Treat any `owner-dues:<month>` issue, open or closed, as that month's issue, and run tests proving own-repo and demo skip, real outside billing, one issue per month and the break test before merging a money script change.

## 2027-01-01 - money scripts could copy the folder filter or EXAMPLE- rule again (K-204) - pre-push-audit

Seen: 2027-01-01

Symptom: after the shared money filter and its tests landed, a new or changed script could write its own skip or EXAMPLE- rule or stop calling `owner_dues` and still pass review and tests until a demo or own-repo folder billed again.

Status: closed.

Cause (K-204): the billable-folder rule lived in `owner_dues.py`, but no checker rule scanned customer and money scripts for a local copy of the skip rule or a hardcoded `EXAMPLE-` check. Only `tests/test_money_hardening.py` covered the paths that existed at the time.

Evidence: before this change `scripts/` had no `check_money_filter_guard.py` and `scripts/check_all.py` ran only rules P1 to P120; a script that listed `customers_dir` and filtered `name.upper().startswith("EXAMPLE-")` or the KingVacua owner locally had no review-time failure. `tests/fixtures/money_filter_guard/copied/scripts/billing.py` reproduces the copy and now fails P121 with the file, line and K-204; `scripts/check_money_filter_guard.py` reports `0 findings` on the current repository. `scripts/owner_dues.py` now owns the shared `EXAMPLE-` predicate (`is_example_folder`), and `customer_status.py`, `customer_cancel.py` and `new_customer_issue.py` call it instead of repeating the prefix check.

Fixed by: added `scripts/check_money_filter_guard.py` (P121) to scan production Python scripts that read customer folders or write money, report, ledger, cancel, mail, status or onboarding results; fail when one defines its own skip or filter logic or hardcodes an `EXAMPLE-`, demo or KingVacua check, and require a call to `owner_dues.is_skipped_folder`, `skipped_folders`, `list_customers` or `list_customers_for_month`; allow only the exact allow list named in the script with one-line reasons (`owner_dues.py` helper, guard itself, index-only onboarding, rehearsal harnesses and sandbox). Wired P121 into `scripts/check_all.py`, `scripts/knowledge_check.py`, both workflows, `README.md`, `docs/OPERATIONS.md`, `docs/SERVICE-RUNBOOK.md`, `docs/RUNBOOK.md` and `reports/guard-breaks-2026-12-17.md`. Added `tests/test_money_filter_guard.py` and fixtures, including a break test that injects a copied filter into `money_summary.py`.

Did not work: relying only on `tests/test_money_hardening.py::SkippedFolderMoneyPathTest`; allow-listing whole money paths; skipping tests or all `check_*` scripts; checking only for the text `EXAMPLE-` without requiring the shared helper call; weakening any existing check or editing another repository.

Guard: P121 - `scripts/check_money_filter_guard.py` scans all customer and money scripts and fails a copied skip or `EXAMPLE-` rule with file, line and K-204; `tests/test_money_filter_guard.py` proves a copied filter fails, a helper caller passes, the helper and allow-listed files are not flagged, and a break test fails on a copied filter in `money_summary.py`.

Prevention (K-204): keep the billable-folder skip rule in `scripts/owner_dues.py` only. Call its shared helper from every path that reads customer folders or writes a money, report, ledger, cancel, mail, status or onboarding result. Do not hardcode `EXAMPLE-`, demo or own-repo checks in another script, keep the allow list exact with one-line reasons, and run `python3 scripts/check_money_filter_guard.py . --repo-name KingVacua/pre-push-audit` before merging any customer or money script change.

## 2027-01-01 - closed month could be billed twice because owner dues skipped closed issues (K-205) - pre-push-audit

Seen: 2027-01-01

Symptom: after a monthly dues issue was closed, running owner dues again for the same month could open a second issue and bill the same customers twice.

Status: closed.

Cause (K-205): `owner_dues.find_existing_issue` skipped issues with `state == "closed"`, and `list_issues` had to request all states, but no review-time rule stopped a later change from restoring a closed-state skip, removing the marker check, or changing `state=all` to `state=open`; only tests in `tests/test_owner_dues.py` and `tests/test_money_breaks.py` covered it.

Evidence: before this change `scripts/` had no `check_owner_dues_issue_guard.py` and `scripts/check_all.py` ran only rules P1 to P121; a change that restored `if issue.get("state") == "closed": continue` in `find_existing_issue` or changed the `list_issues` query from `state=all` to `state=open` passed every P rule. `tests/fixtures/owner_dues_issue_guard/closed_skip/scripts/owner_dues.py` and `open_only/scripts/owner_dues.py` reproduce both breaks and now fail P122 with the file, line and K-205; `scripts/check_owner_dues_issue_guard.py` reports `0 findings` on the current repository.

Fixed by: added `scripts/check_owner_dues_issue_guard.py` (P122) to read `scripts/owner_dues.py` when present, require the `MARKER = "owner-dues:%s"` constant, require `find_existing_issue` to check `body_has_marker` and not inspect issue state, and require `list_issues` to request `"state": "all"`; findings name the file, line and K-205. Wired P122 into `scripts/check_all.py`, `scripts/knowledge_check.py`, both workflows, `README.md`, `docs/OPERATIONS.md`, `docs/SERVICE-RUNBOOK.md`, `docs/RUNBOOK.md` and `reports/guard-breaks-2026-12-17.md`. Added `tests/test_owner_dues_issue_guard.py` and fixtures, including a break test that injects a closed-state skip and an open-only query into the real `scripts/owner_dues.py`.

Did not work: relying only on `tests/test_owner_dues.py` and `tests/test_money_breaks.py`; checking only that the marker string exists without requiring `state=all` or rejecting a state filter; allow-listing `owner_dues.py`; weakening any existing check or editing another repository.

Guard: P122 - `scripts/check_owner_dues_issue_guard.py` scans `scripts/owner_dues.py` and fails a state filter in `find_existing_issue`, a missing `body_has_marker` call, a `list_issues` query that is not `state=all`, or a changed marker constant with file, line and K-205; `tests/test_owner_dues_issue_guard.py` proves the closed-skip and open-only fixtures fail, the clean fixture and absent file pass, the CLI reports file, line and summary, and a break test fails on the real `owner_dues.py`.

Prevention (K-205): keep `owner_dues.find_existing_issue` independent of issue state and keep `list_issues` on `state=all`, so any open or closed `owner-dues:<month>` issue blocks a second issue for that month. Run `python3 scripts/check_owner_dues_issue_guard.py . --repo-name KingVacua/pre-push-audit` before merging any `owner_dues.py` change.

## 2027-01-01 - owner dues demo and KingVacua own-repo skip had no rule guard (K-206) - pre-push-audit

Seen: 2027-01-01

Symptom: after K-202 fixed owner dues billing of the KingVacua demo repository, a later change to `scripts/owner_dues.py`, `scripts/add_customer_from_request.py` or `customers/index.json` could remove the example, demo or own-repo skip, stop printing the skipped count or drop the demo marker and let a KingVacua demo repository be billed again.

Status: closed.

Cause (K-206): the K-202 fix was protected only by tests in `tests/test_owner_dues.py` and `tests/test_money_breaks.py`. No P rule checked that `owner_dues.py` skips EXAMPLE- folders, folders marked demo and folders owned by KingVacua, that `skipped_folders` and `list_customers` use that check, that `render_body` and `open_monthly_issue` print the skipped count, that `add_customer_from_request.refresh_index` keeps the demo marker, or that KingVacua entries in `customers/index.json` carry `"demo": true`.

Evidence: before this change `scripts/` had no `check_owner_dues_billing_guard.py` and `scripts/check_all.py` ran only rules P1 to P122; a change that removed `if entry.get("demo") is True: return True`, removed the `_repository_owner(...) == OWN_OWNER` check, removed the skipped count line, removed the demo marker preservation in `refresh_index` or unmarked the KingVacua index entry passed every P rule. `tests/fixtures/owner_dues_billing_guard/` reproduces each break and now fails P123 with the file, line and K-206; `scripts/check_owner_dues_billing_guard.py` reports `0 findings` on the current repository.

Fixed by: added `scripts/check_owner_dues_billing_guard.py` (P123) to read `scripts/owner_dues.py`, `scripts/add_customer_from_request.py` and `customers/index.json` when present, require the KingVacua owner constant, example and demo skips, the owner compare, the shared skipped folder list, the skipped count in issue bodies and no-customer lines, conditional demo marker preservation on index refresh and `"demo": true` on KingVacua index entries; findings name the file, line and K-206. Wired P123 into `scripts/check_all.py`, `scripts/knowledge_check.py`, both workflows, `README.md`, `docs/OPERATIONS.md`, `docs/SERVICE-RUNBOOK.md`, `docs/RUNBOOK.md` and `reports/guard-breaks-2026-12-17.md`; added the guard script to the P121 allow list with a one-line reason because it reads the customer index only to check the billing guard. Added `tests/test_owner_dues_billing_guard.py` and fixtures, including break tests on the real `scripts/owner_dues.py`, `scripts/add_customer_from_request.py` and `customers/index.json`.

Did not work: relying only on `tests/test_owner_dues.py` and `tests/test_money_breaks.py`; checking only folder names; requiring only the demo marker without the KingVacua owner skip; skipping an absent file or a repository without `owner_dues.py`; weakening any existing check or editing another repository.

Guard: P123 - `scripts/check_owner_dues_billing_guard.py` scans `scripts/owner_dues.py`, `scripts/add_customer_from_request.py` and `customers/index.json` and fails a wrong `OWN_OWNER`, missing example/demo/own-repo skip, missing skipped count, dropped demo marker or unmarked KingVacua index entry with file, line and K-206; `tests/test_owner_dues_billing_guard.py` proves the failing fixtures, clean fixture, absent files, CLI output and break tests on the real files.

Prevention (K-206): keep the example, demo and KingVacua own-repo skip in `owner_dues._is_skipped` and use it from `skipped_folders` and `list_customers`, keep the skipped count on every dues issue body and no-customer line, keep conditional demo marker preservation in `add_customer_from_request.refresh_index`, and keep KingVacua entries in `customers/index.json` marked `"demo": true`. Run `python3 scripts/check_owner_dues_billing_guard.py . --repo-name KingVacua/pre-push-audit` before merging any owner dues, demo marker or customer index change.

## 2027-01-01 - customer workflow YAML parser had no rule guard (K-207) - pre-push-audit

Seen: 2027-01-01

Symptom: after K-201 fixed the customer trial, a later change to `scripts/workflow_text.py`, `scripts/check_workflow_state.py` or `scripts/customer_scan.py` could remove support for a valid workflow YAML form or weaken the strict parse path and bring back false Medium findings without failing a P rule.

Status: closed.

Cause (K-207): the K-201 fix was protected only by tests in `tests/test_workflow_yaml.py` and `tests/test_customer_scan.py`. No P rule checked that `scripts/workflow_text.py` keeps flow maps with quoted values, multi-line flow collections, plain scalar continuations, a plain scalar under an empty key and anchored block scalars, that `_validate_quoted` and `_validate_flow` still raise `WorkflowParseError`, that `scripts/check_workflow_state.py` still calls `load_yaml` with `strict=True`, or that `scripts/customer_scan.py` still calls `check_workflow_state.check_findings` and keeps its Medium fallback.

Evidence: before this change `scripts/` had no `check_customer_yaml_guard.py` and `scripts/check_all.py` ran only rules P1 to P123; a change that removed `tail = _flow_tail(content)` in `load_yaml`, removed `_validate_flow(t, line, strict)`, changed `load_yaml(text, strict=True)` to `strict=False`, replaced the `check_workflow_state.check_findings` call with an empty list or changed the fallback severity from `medium` to `low` passed every P rule. `tests/fixtures/customer_yaml_guard/` and the real-file break tests in `tests/test_customer_yaml_guard.py` reproduce each break and now fail P124 with the file, line and K-207; `scripts/check_customer_yaml_guard.py` reports `0 findings` on the current repository.

Fixed by: added `scripts/check_customer_yaml_guard.py` (P124) to read `scripts/workflow_text.py`, `scripts/check_workflow_state.py` and `scripts/customer_scan.py` when present, require the valid YAML form support, parse-error raises, strict state reader, customer state scan call and Medium fallback; findings name the file, line and K-207. Wired P124 into `scripts/check_all.py`, `scripts/knowledge_check.py`, both workflows, `README.md`, `docs/OPERATIONS.md`, `docs/SERVICE-RUNBOOK.md`, `docs/RUNBOOK.md` and `reports/guard-breaks-2026-12-17.md`. Added `tests/test_customer_yaml_guard.py` and fixtures, including break tests on the real `scripts/workflow_text.py`, `scripts/check_workflow_state.py` and `scripts/customer_scan.py`. Updated the K-201 guard from manual to P124.

Did not work: relying only on `tests/test_workflow_yaml.py` and `tests/test_customer_scan.py`; lowering the Medium fallback or allowing a non-strict parse; skipping the parser or state checker when those files exist; weakening any existing check or editing another repository.

Guard: P124 - `scripts/check_customer_yaml_guard.py` scans `scripts/workflow_text.py`, `scripts/check_workflow_state.py` and `scripts/customer_scan.py` and fails missing valid YAML form support, removed invalid-YAML raises, a non-strict `load_yaml` call, a removed customer state scan call or a missing Medium fallback with file, line and K-207; `tests/test_customer_yaml_guard.py` proves the failing fixtures, absent files, CLI output and break tests on the real files.

Prevention (K-207): keep the strict YAML reader support for inline flow maps with quoted values, multi-line flow collections, plain scalar continuations, a plain scalar under an empty key and anchored block scalars, keep invalid quoted and flow YAML rejected, keep every `load_yaml` call in `check_workflow_state.py` strict, and keep the customer scan on `check_workflow_state.check_findings` with the Medium fallback. Run `python3 scripts/check_customer_yaml_guard.py . --repo-name KingVacua/pre-push-audit` before merging any workflow YAML reader or customer scan change.

## 2027-01-01 - schedule health failed on three known external FAILING workflows (K-208) - pre-push-audit, vacua-site

Seen: 2027-01-01

Symptom: the `schedule health` run 53209256893 on `main` head 3846c387d056dea8648a4ae383ec3a303c8a4de3 failed in step `Check every scheduled workflow` with `##[error]Process completed with exit code 1.` after printing `88 scheduled workflows across 18 repositories: 85 OK, 0 STALE, 3 FAILING, 0 NEVER RAN, 0 UNKNOWN, 0 parse errors, 0 API errors.` and `Allow-list hid 0 workflows.`

Cause (K-208): rule P61 counts a scheduled workflow as `FAILING` when its last 3 runs on `main` all failed. At the scan time three workflows were `FAILING` for known causes owned outside this change: `KingVacua/pre-push-audit/.github/workflows/check-workflows.yml` failed on the external `KingVacua/vacua-site` K-182 numbering gap reported by P119 and on the live site runtime check; `KingVacua/pre-push-audit/.github/workflows/customer-trial.yml` failed because two outside repositories got worse (`home-assistant/core` high +1, `python/cpython` high +2); `KingVacua/vacua-site/.github/workflows/live-watch.yml` failed in the site repository. The shipped allow-list `contract/schedule-health-allow.json` had no entries and a test pinned it empty, so every known external red kept P61 red.

Evidence: the schedule health log line `KingVacua/pre-push-audit .github/workflows/check-workflows.yml cron='23 3,15 * * *' expected_gap=12h last_run=2027-01-01T22:08:28Z last_success=- state=FAILING scan_time=2027-01-01T22:27:02Z age=19m reason='last 3 runs all failed' next_action='open https://github.com/KingVacua/pre-push-audit/actions/workflows/check-workflows.yml and fix the failing run'`, the line `KingVacua/pre-push-audit .github/workflows/customer-trial.yml cron='37 6 1 * *' expected_gap=31d last_run=2027-01-01T16:03:32Z last_success=- state=FAILING scan_time=2027-01-01T22:27:02Z age=6h 24m reason='last 3 runs all failed'`, the line `KingVacua/vacua-site .github/workflows/live-watch.yml cron='*/30 * * * *' expected_gap=30m last_run=2027-01-01T21:27:56Z last_success=2027-01-01T18:41:29Z state=FAILING scan_time=2027-01-01T22:27:02Z age=59m reason='last 3 runs all failed'`, the summary line `88 scheduled workflows across 18 repositories: 85 OK, 0 STALE, 3 FAILING, 0 NEVER RAN, 0 UNKNOWN, 0 parse errors, 0 API errors.` and `Allow-list hid 0 workflows.`. Workflow checker run 53207045584 failed only at `KingVacua/vacua-site/app/data/ci-causes.md:1: P119 K-182 is a gap in the numbering (K-1 to K-184) (K-199).`, and check-workflows run 53204160524 on the earlier main head 0baa295 failed on the same P119 line. Customer trial run 53162982990 on head e2c03e7 logged `Trial failed: 2 repositories got worse.` with `home-assistant/core: now 160 (high 118, medium 0, low 42); accepted 157 (high 117, medium 0, low 40)` and `python/cpython: now 129 (high 61, medium 0, low 68); accepted 127 (high 59, medium 0, low 68)`. P127 was not the cause: the P124 step passed, no P124 finding appears in the log, there were 0 parse errors and 0 API errors, and the customer-trial and check-workflows failures happened before the P127 merge at 22:08 UTC.

Fixed by: added three explained entries to `contract/schedule-health-allow.json` for `check-workflows.yml` FAILING, `customer-trial.yml` FAILING and `vacua-site` `live-watch.yml` FAILING, each with a one-line reason that names the external owner queue and K-208; the plain workflow lines still print the real `FAILING` state and the summary names the hidden count. Replaced the empty-allow-list test in `tests/test_schedule_health.py` with `test_shipped_allowlist_explains_known_failing_workflows`, which reads the real allow-list file and requires the three known workflows to be explained and hidden with exit 0, plus the break test `test_break_real_allowlist_dropped_entry_or_blank_reason_fails`, which mutates a copy of the real allow-list file and requires P61 to exit 1 when an entry is dropped or its reason is blanked. Updated the P119 range test to K-208 and regenerated `docs/RUNBOOK.md` and `reports/no-automated-guard.md`. No threshold, grace, rule or workflow was changed.

Did not work: blaming the P127/P124 rule or test did not match the log because P124 passed and the failures predate the merge; regenerating `data/schedule-coverage.json` would not help because P61 does not read it; widening grace or hiding UNKNOWN, parse or API errors would weaken P61; editing `vacua-site` is outside this repository and belongs to the site owner.

Guard: P61 - `scripts/schedule_health.py` reads `contract/schedule-health-allow.json` and still prints each allowed workflow's real state and reason; `tests/test_schedule_health.py` requires the known FAILING workflows to be explained with K-208, requires exit 0 when they are hidden, and requires exit 1 when the real allow-list file is broken.

Prevention (K-208): when P61 reports `FAILING`, read each plain line and confirm the cause from that workflow's failed run logs before changing code. If all failures belong to a known external owner queue, add exactly that repo, workflow, `FAILING` state and a one-line reason with the owner and K number to `contract/schedule-health-allow.json`; remove the entry when the workflow turns healthy, because a healthy allowed entry fails. Never widen the grace or gap thresholds, never hide `UNKNOWN`, parse or API errors, and never edit another repository to clear a line. Run `python3 -m unittest tests.test_schedule_health` and `python3 scripts/schedule_health.py` before merging a schedule health change.

Status: closed.

## 2027-01-02 - runtime check failed while the site was closed for construction (K-209) - pre-push-audit

Seen: 2027-01-02

Symptom: the `runtime-check` job in run 53285621159 failed in step `Check the live site` with `FAIL https://vacuainterval.com/: status 503 (expected 200)`, `FAIL https://vacuainterval.com/pricing: status 503 (expected 200 with $9.77)` and `FAIL https://vacuainterval.com/fix-log: status 503 (expected 200)`.

Status: closed.

Cause (K-209): `scripts/failure_triage.py::check_runtime` hardcoded HTTP 200 for `/`, `/pricing` and `/fix-log` and had no construction-mode awareness. The site is closed on purpose with `VACUA_CONSTRUCTION=1`, so all three closed public routes answer 503 with the construction screen and the check could never pass while construction was on. The health route allow list was not the cause (`/healthz` returns 200 by design) and the base URL was not stale (`https://vacuainterval.com` is the configured live URL).

Evidence: the job log lines above all report 503 expected 200; live requests returned HTTP 503 with `<title>Under construction | VacuaInterval</title>`; `/healthz` returned 200 `ok`; the `vacua-site` repository variable `VACUA_CONSTRUCTION=1` exists and `pre-push-audit` has no such variable, so the runtime check reads the live root response when the environment flag is absent.

Fixed by: `check_runtime` now resolves the construction state from an explicit value, then `VACUA_CONSTRUCTION` in the environment, then a live root 503 that names the construction screen. While construction is on, all three closed routes must answer 503 with the construction marker; after cutover they must answer 200 and `/pricing` must still show `$9.77`. `tests/test_failure_triage.py::RuntimeTest` has one test for construction on, one for cutover off, and one proving a closed route returning 200 during construction still fails.

Did not work: expecting `/healthz` to stand in for the buyer pages checks the wrong route; leaving 200 as the only expected status keeps the check red during construction; accepting any status would hide real 404, 500 or missing-price faults.

Guard: P97 - `scripts/failure_triage.py` and `tests/test_failure_triage.py::RuntimeTest` prove the 503 construction state, the 200 cutover state and the failing mixed state; the scheduled `runtime-check` job runs the live check.

Prevention (K-209): every live check that can run during construction must read the construction state before it sets its expected status, keep strict per-state expectations (503 under construction only while the flag or root marker is on, 200 and `$9.77` when off), and prove both states plus a wrong-status failure in tests.

## 2027-01-02 - P108 treated site configuration flags as launch values (K-210) - pre-push-audit

Seen: 2027-01-02

Symptom: the `check` job in run 53285621159 failed first at `KingVacua/vacua-site/.github/workflows/live-watch.yml:28: P108 a missing value is not named in the skip line: job 'watch' uses launch value VACUA_CONSTRUCTION but the gate does not name it (K-87).`, followed by `payment-links-check.yml:19` and `perf-budget.yml:28` P108 findings.

Status: closed.

Cause (K-210): `scripts/check_launch_gate.py` treated every `${{ vars.* }}` and `${{ secrets.* }}` value in a job as a launch value that the shared skip gate must name. `VACUA_CONSTRUCTION` is a mode flag read only in a step already guarded by `steps.launch_gate.outputs.ready == 'true'`, and `VACUA_PAYPAL_LINK` and `VACUA_SQUARE_LINK` feed the weekly payment-link guard, which is not launch-gated. These flags are not launch blockers.

Evidence: the three log lines name `VACUA_CONSTRUCTION` in `live-watch.yml` and `perf-budget.yml` and a scheduled job with no gate in `payment-links-check.yml`; both construction reads sit after the ready guard, and `payment-links-check.yml` uses only `VACUA_PAYPAL_LINK` and `VACUA_SQUARE_LINK` for its link check.

Fixed by: added `NON_LAUNCH_VALUES` for `VACUA_CONSTRUCTION`, `VACUA_PAYPAL_LINK` and `VACUA_SQUARE_LINK` in `scripts/check_launch_gate.py` and excluded them from `_job_launch_values` and `_job_has_launch_env`. An undeclared launch value such as `FIXTURE_EXTRA_TOKEN` still fails P108; new tests prove `VACUA_CONSTRUCTION` in a guarded step and a payment-link guard without a gate pass.

Did not work: editing the `vacua-site` workflows is outside this repository; ignoring every undeclared environment value would hide a real missing launch value; deleting P108 would weaken the launch-gate rule.

Guard: P108 - `scripts/check_launch_gate.py` and `tests/test_launch_gate_guard.py` keep the missing-value, skip-while-ready, network-before-gate and unguarded-step failures, and add the construction-flag and payment-link cases.

Prevention (K-210): classify a config flag as a launch value only when it can block launch; keep construction and payment-link configuration in an explicit non-launch set, and add a test proving a new undeclared token still fails P108.

## 2027-01-02 - process guard had no exact entry for the site payment status writer (K-211) - pre-push-audit

Seen: 2027-01-02

Symptom: the `process-guard` job in run 53285621159 failed first at `KingVacua/vacua-site: pushes to protected branch main: .github/workflows/payment-links-check.yml` and ended with `process guard: 1 finding(s) in 1 of 18 repos.`

Status: closed.

Cause (K-211): `scripts/process_guard.py` rule 4 allowed pushes to a protected branch only for the known customer-report writers in `KingVacua/pre-push-audit`. The site's `payment-links-check.yml` is a known status writer that commits only `app/data/payment_links_status.json` for the owner dashboard, so the guard flagged it as an unauthorized protected-branch push.

Evidence: the job log line above names `KingVacua/vacua-site` and `.github/workflows/payment-links-check.yml`; the workflow commits only the payment-link status file; before this change only the seven `KNOWN_CUSTOMER_WRITERS` in `KingVacua/pre-push-audit` were exempt.

Fixed by: added an exact `KNOWN_STATUS_WRITERS` entry for `("KingVacua/vacua-site", "payment-links-check.yml")` with its one-line reason and skipped that pair in the protected-branch check. Tests prove the exact site pair passes while the same workflow name in another repository still fails.

Did not work: editing `vacua-site` is forbidden from this repository; allowing every `vacua-site` workflow would hide real protected-branch pushes; removing the protected-branch rule would weaken P88.

Guard: P88 - `scripts/process_guard.py` and `tests/test_process_guard.py` keep the protected-branch failure tests and add the exact site status-writer allow case plus the other-repository failure case.

Prevention (K-211): keep protected-branch exceptions to an exact repository and file pair with a stated reason, and add a test that the same file in another repository still fails.

## 2027-01-02 - P119 reported external note numbering gaps as pre-push-audit drift (K-212) - pre-push-audit

Seen: 2027-01-02

Symptom: after the P108 fix, the `check` job still failed on `KingVacua/vacua-site/app/data/ci-causes.md:1` with 23 P119 findings `K-186` to `K-208 is a gap in the numbering (K-1 to K-217) (K-199).`

Status: closed.

Cause (K-212): `scripts/check_generated_drift.py` ran the numbering-gap check on every repository's note, including the external `app/data/ci-causes.md` copy in `KingVacua/vacua-site`. Numbering continuity belongs to the canonical note in `plans/knowledge/ci-causes.md`; the external site note's missing numbers are owned by the site repository and its generated data still matched its own note, so pre-push-audit could not fix them without editing another repository.

Evidence: the check job log lines above name 23 gaps in `KingVacua/vacua-site/app/data/ci-causes.md`; a local P119 run on a fresh `vacua-site` checkout printed the same 23 gaps while the note-to-JSON and note-to-state comparisons reported no missing, extra, duplicate or title findings.

Fixed by: `check_generated_drift.py` now reports numbering gaps only for the canonical `plans/knowledge/ci-causes.md` note. External `app/data/ci-causes.md` notes still fail any missing entry, extra entry, duplicate id or title mismatch. A new test moves the gap fixture to the external note path and expects no drift finding, while the canonical gap fixture still fails.

Did not work: editing `vacua-site` is forbidden from this repository; skipping all P119 checks on external notes would hide generated data drift; adding 23 allow-list entries would hide the same drift the rule exists to catch.

Guard: P119 - `scripts/check_generated_drift.py` and `tests/test_generated_drift.py` keep every canonical drift fixture and add the external-note gap case.

Prevention (K-212): keep numbering-gap enforcement on the canonical note and keep comparing every generated mirror's ids and titles on external notes; never edit another repository to satisfy a local check.

## 2027-01-02 - payment links could drift out of the one PAYMENT_LINKS constant (K-213) - pre-push-audit

Seen: 2027-01-02

Symptom: after the two payment links moved into `PAYMENT_LINKS` in `scripts/customers_watch.py`, a later change could write either link by hand in a script, template or report text, forget the constant, or bring back the dead old PayPal address and still pass every existing rule until a customer saw a wrong link.

Status: closed.

Cause (K-213): no P rule locked the one `PAYMENT_LINKS` constant or scanned the repository for copied links, the dead old PayPal address or the PayPal handle in template or report text. Only tests in `tests/test_customers_watch.py`, `tests/test_owner_dues.py`, `tests/test_new_customer_issue.py` and the money cycle tests covered the paths that existed at the time.

Evidence: before this change `scripts/` had no `check_payment_link_guard.py` and `scripts/check_all.py` ran only rules P1 to P124. A production script or template that wrote a live PayPal or Cash App link by hand, a report that showed the dead old address, or a removed or changed `PAYMENT_LINKS` constant passed every P rule. The new guard now fails each case with the file, line and K-213, and reports `0 findings` on the current repository.

Fixed by: added `scripts/check_payment_link_guard.py` (P125) to require one top-level `PAYMENT_LINKS` string constant in `scripts/customers_watch.py` with the exact PayPal and Cash App links, refuse either live link written by hand in production files, fail the dead old PayPal address anywhere in the checkout, fail the PayPal handle in template or report text outside the constant, and fail loud when a file cannot be read. Tests and generated customer report files under `customers/*/reports/` may show the live links they assert or deliver; the dead address check still runs on them, and a repository without `scripts/customers_watch.py` is skipped. Wired P125 into `scripts/check_all.py`, `scripts/knowledge_check.py`, `.github/workflows/pre-push-audit.yml`, `README.md`, `plans/knowledge/ci-causes.md`, `docs/RUNBOOK.md` and `reports/guard-breaks-2026-12-17.md`. Added `tests/test_payment_link_guard.py`, including the clean fixture, hand-written PayPal and Cash App cases, dead address, handle text, missing or changed constant, unreadable-file loud fail, CLI data and a break test on the real `scripts/owner_dues.py`.

Did not work: relying only on the existing tests that pin the output links; scanning tests and generated customer report output as production text would flag the expected links and weaken the tests; editing the site repository from this repository is forbidden; skipping a repository that lacks `scripts/customers_watch.py` keeps the all-repository check from crying wolf on repositories with no customer payment files.

Guard: P125 - `scripts/check_payment_link_guard.py` reads the checkout when `scripts/customers_watch.py` exists and fails a missing or changed `PAYMENT_LINKS` constant, a hand-written live link, the dead old PayPal address anywhere, or the PayPal handle in template or report text with file, line and K-213; `tests/test_payment_link_guard.py` proves the failing fixtures, clean fixture, skip case, unreadable-file loud fail and a break test on the real `scripts/owner_dues.py`.

Prevention (K-213): keep both payment links in the one `PAYMENT_LINKS` constant in `scripts/customers_watch.py` and import it wherever a report, mail body or issue body needs the links. Never copy either link into a script, template or report text, never use the dead old PayPal address, and do not let the PayPal handle stand alone in template or report text. Run `python3 scripts/check_payment_link_guard.py . --repo-name KingVacua/pre-push-audit` before merging any payment link, report template or customer output change.

