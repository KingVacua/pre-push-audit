# Run cancellation audit (P75, rule P74)

Date: 2026-12-22. Rule: `scripts/check_run_cancellation.py` (P74, cause K-90).

The rule reads every `.github/workflows/*.yml` and `*.yaml` file in a checkout and reports every workflow-level or job-level `concurrency` block whose `cancel-in-progress` is true and whose `group` is keyed on a ref (`github.ref`, `github.ref_name`, `github.head_ref` or `github.base_ref`) with no commit id. A key that already has a commit id such as `github.sha`, `github.event.pull_request.head.sha` or `github.event.workflow_run.head_sha` passes, as does `cancel-in-progress: false` or a group key with no ref.

Command run on fresh clones of all 18 contract repositories:

```
python3 scripts/check_run_cancellation.py . --repo-name KingVacua/pre-push-audit --clones repos
```

Totals: **35 findings in 17 repositories** (0 in `KingVacua/VacuaInterval-RiftWardens`). **33 fixed in 16 repositories** in P75; the last **2 in `KingVacua/vacua-site`** were fixed by PR #120 (see the P77 update below). Of the 35 findings, **33 were real risks** (a merge or healer waits on the job, or the run writes a report or backup) and **2 were harmless** (single-purpose push/dispatch checks with no report or backup: `VacuaInterval` `book-vacua-registry-baseline.yml` and `state-drift.yml`). The two harmless findings got the same safe commit-id key change so the fleet guard stays clean; `cancel-in-progress: true` stayed in place everywhere it was already true.

**P77 update (2026-12-23):** `KingVacua/vacua-site` PR #120 (merge `0f58180d`) fixed the 2 findings that P75 left there, and the site tests, signup e2e and pre-push audit went green on `main`. P77 removed the last `--skip-p74` from `.github/workflows/check-workflows.yml`, and a fresh clone of `KingVacua/vacua-site` at `main` reports 0 P74 findings. A break test in `tests/test_check_all.py` fails if any skip for a repository comes back.

The known shape is K-83/K-90: on 2026-12-21 merge commit `a1c53a9b` in `KingVacua/VacuaInterval-GraphicNovel` had `pre-push audit` and `status` cancelled together while `ci` and `book backup` passed. A ref-only `concurrency` group with `cancel-in-progress: true` let a duplicate push run on the same branch cancel the older attempt, so the merge looked red when it was not. `status.yml` now uses `cancel-in-progress: false`; this sweep found the ref-only shape with literal `cancel-in-progress: true` in 35 blocks.


## Pull requests and merge commits

Every fix landed through one pull request per repository after every job on that pull request passed. Merges are squash commits on `main`.

| Repo | PR | Merge commit |
| --- | --- | --- |
| `KingVacua/apollyon-core` | #13 | `35c6824557a353092ba461b5a466cfc4de1189ca` |
| `KingVacua/ApollyonCore` | #22 | `ce190efd75610d241075fcf6d296090305061381` |
| `KingVacua/automations` | #46 | `52f801c55d1d5ab0637544cefd7a467b19acc25a` |
| `KingVacua/db-hygiene-audit` | #14 | `cdd64233afd6a9b0027c71c263e7a91ebcb526b7` |
| `KingVacua/Helios` | #18 | `e948da0918d06afed4bf743cc4015ba4c6582bab` |
| `KingVacua/my-device` | #21 | `cd928949ad0487704083128c41f7ac6e7b416337` |
| `KingVacua/Orca` | #53 | `886241ade3f24def22f54c18f7b4c5bbc0fc4b3b` |
| `KingVacua/pre-push-audit` | this PR | squash merge on `main` |
| `KingVacua/StepOne` | #21 | `d0c51778075846947e17711b5451b6ef6888f154` |
| `KingVacua/Stocks-Financial` | #23 | `1a864a7b90eec511118844d88781257271373d7a` |
| `KingVacua/vacua-bridge` | #22 | `938a6cade466c437fb4a0da45a99e74be8b3ba76` |
| `KingVacua/vacua-inbox` | #21 | `9378c9ff55cf5fb3cb0a8c2b5604d98ef8ad3dbb` |
| `KingVacua/vacua-prompt-library` | #20 | `3f4c39947cc4b52427d99b092907a8e6569acfff` |
| `KingVacua/VacuaInterval` | #114 | `c870df8d79a468da62d87087d785870c7e978d66` |
| `KingVacua/VacuaInterval-Canon` | #37 | `1589b1eb494213a473898896b8b8de5e40bf363e` |
| `KingVacua/VacuaInterval-GraphicNovel` | #95 | `141ee0a7eac549311f9caee87292a75dbb38a5fa` |

In `KingVacua/VacuaInterval`, the first PR run found that using `${{ github.workflow }}` alone in two reusable (`workflow_call`) workflows collided with their caller's group and GitHub cancelled the run as a deadlock. The branch was updated to keep the existing unique prefixes (`book-vacua-registry-baseline-` and `validator-properties-`) before `${{ github.workflow }}` and the commit id; all 18 PR jobs then passed and PR #114 merged.

## Findings

| # | Repo | File:line | Owner | Group line before | Risk | Action |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `KingVacua/apollyon-core` | `.github/workflows/ci.yml:18` | workflow | `group: ci-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 2 | `KingVacua/ApollyonCore` | `.github/workflows/pre-push-audit.yml:16` | workflow | `group: pre-push-audit-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 3 | `KingVacua/automations` | `.github/workflows/ci.yml:34` | workflow | `group: ci-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 4 | `KingVacua/automations` | `.github/workflows/self-check-template.yml:20` | workflow | `group: self-check-template-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 5 | `KingVacua/db-hygiene-audit` | `.github/workflows/pre-push-audit.yml:16` | workflow | `group: pre-push-audit-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 6 | `KingVacua/Helios` | `.github/workflows/pre-push-audit.yml:16` | workflow | `group: pre-push-audit-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 7 | `KingVacua/my-device` | `.github/workflows/validate.yml:14` | workflow | `group: validate-usages-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 8 | `KingVacua/my-device` | `.github/workflows/workflow-check.yml:32` | workflow | `group: workflow-check-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 9 | `KingVacua/Orca` | `.github/workflows/ci.yml:14` | workflow | `group: ci-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 10 | `KingVacua/Orca` | `.github/workflows/pre-push-audit.yml:19` | workflow | `group: pre-push-audit-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 11 | `KingVacua/Orca` | `.github/workflows/self-check-template.yml:20` | workflow | `group: self-check-template-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 12 | `KingVacua/pre-push-audit` | `.github/workflows/pre-push-audit.yml:21` | workflow | `group: pre-push-audit-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 13 | `KingVacua/pre-push-audit` | `.github/workflows/self-check-template.yml:20` | workflow | `group: self-check-template-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 14 | `KingVacua/StepOne` | `.github/workflows/workflow-check.yml:28` | workflow | `group: workflow-check-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 15 | `KingVacua/Stocks-Financial` | `.github/workflows/ci.yml:10` | workflow | `group: ci-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 16 | `KingVacua/Stocks-Financial` | `.github/workflows/pre-push-audit.yml:16` | workflow | `group: pre-push-audit-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 17 | `KingVacua/vacua-bridge` | `.github/workflows/pre-push-audit.yml:16` | workflow | `group: pre-push-audit-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 18 | `KingVacua/vacua-bridge` | `.github/workflows/test.yml:10` | workflow | `group: bridge-tests-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 19 | `KingVacua/vacua-inbox` | `.github/workflows/validate.yml:13` | workflow | `group: validate-inbox-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 20 | `KingVacua/vacua-inbox` | `.github/workflows/workflow-check.yml:36` | workflow | `group: workflow-check-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 21 | `KingVacua/vacua-prompt-library` | `.github/workflows/pre-push-audit.yml:16` | workflow | `group: pre-push-audit-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 22 | `KingVacua/vacua-site` | `.github/workflows/pre-push-audit.yml:16` | workflow | `group: pre-push-audit-${{ github.ref }}` | real risk (merge check; site owner) | left unchanged; cannot edit `KingVacua/vacua-site` in P75 |
| 23 | `KingVacua/vacua-site` | `.github/workflows/signup-e2e.yml:15` | workflow | `group: signup-e2e-${{ github.ref }}` | real risk (merge check; site owner) | left unchanged; cannot edit `KingVacua/vacua-site` in P75 |
| 24 | `KingVacua/VacuaInterval` | `.github/workflows/book-vacua-canon-verify.yml:11` | workflow | `group: book-vacua-canon-${{ github.event_name }}-${{ github.event.pull_request.number || github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 25 | `KingVacua/VacuaInterval` | `.github/workflows/book-vacua-registry-baseline.yml:18` | workflow | `group: book-vacua-registry-baseline-${{ github.workflow }}-${{ github.ref }}` | harmless (single-purpose push/dispatch check, no report or backup) | kept `book-vacua-registry-baseline-` prefix and added commit id so the called run shares no group with its caller; `cancel-in-progress: true` kept |
| 26 | `KingVacua/VacuaInterval` | `.github/workflows/book-vacua-storyflow-tests.yml:25` | workflow | `group: book-vacua-coordinated-${{ github.event_name }}-${{ github.event.pull_request.number || github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 27 | `KingVacua/VacuaInterval` | `.github/workflows/book-vacua-validator-properties.yml:26` | workflow | `group: validator-properties-${{ github.workflow }}-${{ github.ref }}-${{ github.event_name }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | kept `validator-properties-` prefix and added commit id so the called run shares no group with its caller; `cancel-in-progress: true` kept |
| 28 | `KingVacua/VacuaInterval` | `.github/workflows/ci-response-check.yml:15` | workflow | `group: ci-response-check-${{ github.workflow }}-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 29 | `KingVacua/VacuaInterval` | `.github/workflows/self-check-template.yml:20` | workflow | `group: self-check-template-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 30 | `KingVacua/VacuaInterval` | `.github/workflows/state-drift.yml:12` | workflow | `group: book-vacua-state-drift-${{ github.ref }}` | harmless (single-purpose push/dispatch check, no report or backup) | fixed anyway with the same commit-id key so P74 stays clean fleet-wide; `cancel-in-progress: true` kept |
| 31 | `KingVacua/VacuaInterval-Canon` | `.github/workflows/ci.yml:12` | workflow | `group: ci-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 32 | `KingVacua/VacuaInterval-Canon` | `.github/workflows/pre-push-audit.yml:16` | workflow | `group: pre-push-audit-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 33 | `KingVacua/VacuaInterval-GraphicNovel` | `.github/workflows/book-backup.yml:10` | workflow | `group: book-backup-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 34 | `KingVacua/VacuaInterval-GraphicNovel` | `.github/workflows/ci.yml:10` | workflow | `group: ci-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
| 35 | `KingVacua/VacuaInterval-GraphicNovel` | `.github/workflows/pre-push-audit.yml:16` | workflow | `group: pre-push-audit-${{ github.ref }}` | real risk (merge or healer waits on this check, or it writes a report/backup) | added commit id to group key; `cancel-in-progress: true` kept |
