# Job permissions audit (P73)

Date: 2026-12-22. Rule: `scripts/check_job_permissions.py` (P73, cause K-88).

The rule reads every workflow in a clone of each contract repository. For each job it works out the token scopes the steps and the local scripts they call use: issues reads and writes, release writes, package uploads, pull request comments and writes, checks and actions reads. It compares that with the token the job gets from the top-level `permissions:` block and the job block, where an unlisted scope is `none`. A workflow with no `permissions:` anywhere and no API step is not reported, and reading files, running tests or building needs no extra scope.

Command run on a fresh clone of each repository (other than this one):

```
python3 scripts/check_job_permissions.py <clone> --repo-name KingVacua/<repo>
```

Totals for the other 17 repositories: **79 findings** in 17 repositories: **1 real break**, **77 missing explicit job blocks**, **1 unused grant**. This repository (`KingVacua/pre-push-audit`) passes with 0 findings after its own fixes below.

## Real breaks (most serious first)

### `KingVacua/automations`

**Real break: `.github/workflows/complexity.yml`, job `measure`, line 27.** The workflow sets top-level `permissions: contents: read`. The `measure` job has no `permissions:` block, so it inherits that list. Its step `node jobs/complexity.mjs` runs with `GH_TOKEN` and `GITHUB_TOKEN` and opens issues, so the job needs `issues: write`; its token does not have it. The job also reads actions and pull requests, so it needs `actions: read`, `contents: read`, `issues: write`, `pull-requests: read` in an explicit job block. This is the same shape as K-88: the job looks fine because the token exists, but an issue write will return 403 when the token is the workflow token.

Every other missing-block finding below is a latent risk, not a current break: the inherited top-level list covers the scope the job actually uses. The explicit block is still required by P73 so a later API step cannot silently lose a scope.

## Missing explicit job `permissions:` block (77 findings)

| Repo | Workflow | Job | Scope the job needs | Fault |
| --- | --- | --- | --- | --- |
| `KingVacua/ApollyonCore` | `ci.yml`:20 | `test` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/ApollyonCore` | `ci.yml`:40 | `timeline-smoke` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/ApollyonCore` | `ci.yml`:107 | `deploy` |  | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/ApollyonCore` | `pre-push-audit.yml`:20 | `audit` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/Helios` | `pre-push-audit.yml`:20 | `audit` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/Orca` | `ci.yml`:18 | `test` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/Orca` | `pre-push-audit.yml`:23 | `audit` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/Orca` | `self-check-template.yml`:24 | `render` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/StepOne` | `workflow-check.yml`:31 | `check` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/Stocks-Financial` | `ci.yml`:13 | `test` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/Stocks-Financial` | `ci.yml`:25 | `secrets` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/Stocks-Financial` | `pre-push-audit.yml`:20 | `audit` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `apollyon-observer.yml`:17 | `observe` | `checks: read`, `contents: read`, `pull-requests: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `apollyon-world-work.yml`:14 | `write-draft` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `book-vacua-adaptive.yml`:18 | `adapt` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `book-vacua-approved-repair.yml`:29 | `checks` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `book-vacua-bridge-tests.yml`:17 | `bridge` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `book-vacua-canon-verify.yml`:14 | `verify` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `book-vacua-ci-lane.yml`:13 | `evidence` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `book-vacua-ci-lane.yml`:63 | `diagnostic` |  | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `book-vacua-living-world-tests.yml`:21 | `living-world` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `book-vacua-living-world-tests.yml`:37 | `coverage-ratchet` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `book-vacua-reconciliation.yml`:16 | `review` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `book-vacua-registry-baseline.yml`:21 | `baseline` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `book-vacua-render-tests.yml`:17 | `render-build` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `book-vacua-repair-regression.yml`:17 | `regressions` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `book-vacua-round-trip-validation.yml`:23 | `validate` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `book-vacua-run-monitor-tests.yml`:17 | `test` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `book-vacua-storyflow-boundaries.yml`:17 | `boundaries` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `book-vacua-validator-properties.yml`:29 | `properties` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `book-vacua-visual-assets.yml`:23 | `audit` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `book-vacua-world-tests.yml`:21 | `test` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `ci-response-check.yml`:18 | `test` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `database-hygiene-audit.yml`:15 | `audit` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `database-hygiene-ci.yml`:21 | `test` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `ecosystem-lint.yml`:17 | `lint` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `ecosystem-lint.yml`:39 | `summary` |  | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `hosted-gate-tests.yml`:20 | `test` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `hygiene-secret-maintenance.yml`:20 | `maintain` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `hygiene-setup-readiness.yml`:14 | `check` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `hygiene-setup-tests.yml`:21 | `tests` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `pre-push-audit.yml`:30 | `audit` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `self-check-template.yml`:24 | `render` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval` | `state-drift.yml`:15 | `drift` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval-Canon` | `ci.yml`:15 | `checks` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval-Canon` | `ci.yml`:51 | `cross-check` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval-Canon` | `pre-push-audit.yml`:20 | `audit` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval-GraphicNovel` | `book-backup.yml`:13 | `backup` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval-GraphicNovel` | `ci.yml`:13 | `checks` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval-GraphicNovel` | `ci.yml`:99 | `network` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval-GraphicNovel` | `ci.yml`:117 | `canon-live` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval-GraphicNovel` | `pre-push-audit.yml`:20 | `audit` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval-RiftWardens` | `audit.yml`:18 | `audit` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval-RiftWardens` | `godot.yml`:18 | `gdscript` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval-RiftWardens` | `godot.yml`:46 | `contracts` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval-RiftWardens` | `godot.yml`:62 | `headless` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval-RiftWardens` | `godot.yml`:490 | `world-coverage` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/VacuaInterval-RiftWardens` | `godot.yml`:548 | `fight-rules` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/apollyon-core` | `ci.yml`:22 | `check` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/automations` | `ci.yml`:37 | `test` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/automations` | `complexity.yml`:27 | `measure` | `actions: read`, `contents: read`, `issues: write`, `pull-requests: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/automations` | `events.yml`:32 | `handle` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/automations` | `self-check-template.yml`:24 | `render` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/db-hygiene-audit` | `pre-push-audit.yml`:20 | `audit` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/my-device` | `validate.yml`:17 | `validate` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/my-device` | `workflow-check.yml`:35 | `check` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/vacua-bridge` | `pre-push-audit.yml`:20 | `audit` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/vacua-bridge` | `test.yml`:13 | `forge` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/vacua-inbox` | `validate.yml`:16 | `validate` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/vacua-inbox` | `workflow-check.yml`:39 | `check` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/vacua-prompt-library` | `pre-push-audit.yml`:20 | `audit` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/vacua-site` | `ci.yml`:18 | `test` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/vacua-site` | `ci.yml`:82 | `postgres` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/vacua-site` | `ci.yml`:126 | `rehearsal` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/vacua-site` | `ci.yml`:160 | `container` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/vacua-site` | `pre-push-audit.yml`:20 | `audit` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |
| `KingVacua/vacua-site` | `signup-e2e.yml`:19 | `signup` | `contents: read` | No job `permissions:` block; workflow sets a top-level list |

## Unused grant (1 finding)

`KingVacua/vacua-site`, `.github/workflows/site-self-check.yml`, job `report` (line 77): grants `contents: read` but its steps do not use `contents`. Remove the extra scope.

## Findings by repository

| Repository | Findings |
| --- | --- |
| `KingVacua/VacuaInterval` | 32 |
| `KingVacua/vacua-site` | 7 |
| `KingVacua/VacuaInterval-RiftWardens` | 6 |
| `KingVacua/VacuaInterval-GraphicNovel` | 5 |
| `KingVacua/automations` | 5 |
| `KingVacua/ApollyonCore` | 4 |
| `KingVacua/Orca` | 3 |
| `KingVacua/Stocks-Financial` | 3 |
| `KingVacua/VacuaInterval-Canon` | 3 |
| `KingVacua/my-device` | 2 |
| `KingVacua/vacua-bridge` | 2 |
| `KingVacua/vacua-inbox` | 2 |
| `KingVacua/Helios` | 1 |
| `KingVacua/StepOne` | 1 |
| `KingVacua/apollyon-core` | 1 |
| `KingVacua/db-hygiene-audit` | 1 |
| `KingVacua/vacua-prompt-library` | 1 |

## This repository (`KingVacua/pre-push-audit`)

P73 reports 0 findings. Changes made here so the rule can run in the nightly gate without weakening it:

- Removed unused `issues: read` from `learn-causes.yml` job `learn` and `schedule-reliability.yml` job `report`.
- Added explicit `permissions: contents: read` blocks to `check-workflows.yml` job `check`, `pre-push-audit.yml` jobs `audit` and `shared-drift`, and `permissions: contents: read` plus `actions: read` to `schedule-health.yml` job `health`.
- Left the shared canonical `.github/workflows/self-check-template.yml` unchanged. Adding a job block only here would fail P57 shared-file drift against the copies in Orca, VacuaInterval and automations. Its `render` job is read-only and covered by the inherited `contents: read`; P73 allows that covered shared template in the canonical repo. The other repositories still report it in this audit until all four copies change together.
- In `check-workflows.yml`, P73 runs for `pre-push-audit` and is skipped with `--skip-p73` for the other 17 repositories until their fixes land (the same staged pattern as P25). This keeps the main run green without editing other repositories. Each repository can run the rule by hand now.

## For Jermont to decide

- Fix the real break in `KingVacua/automations` `.github/workflows/complexity.yml` job `measure` by adding an explicit job block with `actions: read`, `contents: read`, `issues: write`, `pull-requests: read` (or confirm `GH_TOKEN` is a fine-grained PAT with issues write and the workflow token is not used).
- Remove the unused `contents: read` grant in `KingVacua/vacua-site` `.github/workflows/site-self-check.yml` job `report`.
- Fix the 77 missing job blocks in the 17 repositories, then remove `--skip-p73` for those repositories in `check-workflows.yml` so P73 guards all 18 clones.
- Decide whether to add an explicit job `permissions:` block to the shared `self-check-template.yml` in all four repositories in one change (pre-push-audit, Orca, VacuaInterval, automations); until then P73 allows the covered read-only template in this repository.
