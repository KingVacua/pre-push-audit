# CI causes

One entry per live break. Each entry names the cause, the evidence, and the rule that stops it coming back. The numbers (K-1, K-2, ...) are the same in every KingVacua repository that keeps this file. K-7 is the workflow-only gap in rule P9; the rest are listed in the repositories that met them.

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

Prevention (K-11): when the canonical `scripts/self_check.py` changes, copy it to every repository's `.github/self-check/self_check.py` and re-render every `.github/workflows/self-check.yml` from the new canonical template in the same change, keeping each repository's own cron lines. Never edit the canonical file to match an old copy, and never weaken the comparison to hide a stale copy.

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

Fixed by: added `scripts/owner_dues.py` and `.github/workflows/owner-dues.yml`. The workflow runs by hand and on day 1 at 07:45 UTC, after customers-watch. It lists every real customer folder except `EXAMPLE-`, opens one issue for the month assigned to KingVacua, and lists each folder, the amount due from `MONTHLY_PRICE`, the total due, and the mail body path to send with the payment link. If the issue already exists, it opens no second one. It sends no mail and takes no money. Updated `docs/SERVICE-RUNBOOK.md`, `docs/OPERATIONS.md`, `README.md`, and the generated runbook.

Did not work: relying on the owner to remember the monthly collection left no tracked reminder and no total due.

Guard: P32

Prevention (K-24): keep `scripts/owner_dues.py` and `.github/workflows/owner-dues.yml` on day 1 after customers-watch, keep one issue per month assigned to KingVacua, and keep the amount due from `MONTHLY_PRICE`. Run `python3 -m unittest discover -s tests -q` after changing the reminder. Never open a second issue for the same month, send mail, or take money.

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
