# Workflow timeouts audit (P83 / P84)

Date: 2026-12-23. Rule: `scripts/check_workflow_timeouts.py` (P83, cause K-95).
Base: `KingVacua/pre-push-audit` `main` at `a5aa0b6f` (P83 merged, PR #229).

The rule reads every `.github/workflows/*.yml` and `*.yaml` file in a fresh
checkout of each contract repository. It reports every job that runs steps and
has no `timeout-minutes`, or sets it to a value other than a plain integer from
1 to 60. A reusable-workflow call job (`uses:` with no steps of its own) and a
job guarded with `if: false` are skipped.

Command run on a fresh clone of every repository (remote `main` verified with
`git ls-remote` before the scan):

```
python3 scripts/check_workflow_timeouts.py <clone> --repo-name KingVacua/<repo>
```

Combined run from this repository:

```
python3 scripts/check_workflow_timeouts.py . --repo-name KingVacua/pre-push-audit --clones <clones-dir>
```

Result: **0 findings** in 18 repositories; **0 jobs need a timeout**.

Totals: 18 repositories, 122 workflow files, 158 jobs: 151 jobs run steps,
7 are reusable-workflow call jobs, 0 are guarded with `if: false`.

The P83 sweep found one finding in this repository:
`KingVacua/pre-push-audit/.github/workflows/red-runs.yml:36: P83 job "audit" has no timeout-minutes (or is above 60)`
(the job set `timeout-minutes: 90`). P83 PR #229 fixed it to
`timeout-minutes: 60`. That finding is closed and is not repeated in the list
below. No other repository had a P83 finding, and a fresh scan on 2026-12-23
still reports 0 findings in all 18 repositories.

## Findings by repository

For each repository: one line per finding, then the number of jobs that need a
timeout. No repository has a finding.

### `KingVacua/ApollyonCore`

No findings. Jobs that need a timeout: 0.

### `KingVacua/Helios`

No findings. Jobs that need a timeout: 0.

### `KingVacua/Orca`

No findings. Jobs that need a timeout: 0.

### `KingVacua/StepOne`

No findings. Jobs that need a timeout: 0.

### `KingVacua/Stocks-Financial`

No findings. Jobs that need a timeout: 0.

### `KingVacua/VacuaInterval`

No findings. Jobs that need a timeout: 0.

### `KingVacua/VacuaInterval-Canon`

No findings. Jobs that need a timeout: 0.

### `KingVacua/VacuaInterval-GraphicNovel`

No findings. Jobs that need a timeout: 0.

### `KingVacua/VacuaInterval-RiftWardens`

No findings. Jobs that need a timeout: 0.

### `KingVacua/apollyon-core`

No findings. Jobs that need a timeout: 0.

### `KingVacua/automations`

No findings. Jobs that need a timeout: 0.

### `KingVacua/db-hygiene-audit`

No findings. Jobs that need a timeout: 0.

### `KingVacua/my-device`

No findings. Jobs that need a timeout: 0.

### `KingVacua/pre-push-audit`

No findings. Jobs that need a timeout: 0.

### `KingVacua/vacua-bridge`

No findings. Jobs that need a timeout: 0.

### `KingVacua/vacua-inbox`

No findings. Jobs that need a timeout: 0.

### `KingVacua/vacua-prompt-library`

No findings. Jobs that need a timeout: 0.

### `KingVacua/vacua-site`

No findings. Jobs that need a timeout: 0.

## Scan counts

| Repository | Workflow files | Jobs | Jobs that run steps | Reusable-workflow jobs | Findings | Jobs needing a timeout |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `KingVacua/ApollyonCore` | 2 | 4 | 4 | 0 | 0 | 0 |
| `KingVacua/Helios` | 1 | 1 | 1 | 0 | 0 | 0 |
| `KingVacua/Orca` | 6 | 7 | 7 | 0 | 0 | 0 |
| `KingVacua/StepOne` | 1 | 1 | 1 | 0 | 0 | 0 |
| `KingVacua/Stocks-Financial` | 4 | 6 | 6 | 0 | 0 | 0 |
| `KingVacua/VacuaInterval` | 38 | 49 | 42 | 7 | 0 | 0 |
| `KingVacua/VacuaInterval-Canon` | 6 | 8 | 8 | 0 | 0 | 0 |
| `KingVacua/VacuaInterval-GraphicNovel` | 6 | 8 | 8 | 0 | 0 | 0 |
| `KingVacua/VacuaInterval-RiftWardens` | 2 | 6 | 6 | 0 | 0 | 0 |
| `KingVacua/apollyon-core` | 1 | 1 | 1 | 0 | 0 | 0 |
| `KingVacua/automations` | 7 | 9 | 9 | 0 | 0 | 0 |
| `KingVacua/db-hygiene-audit` | 1 | 1 | 1 | 0 | 0 | 0 |
| `KingVacua/my-device` | 2 | 2 | 2 | 0 | 0 | 0 |
| `KingVacua/pre-push-audit` | 25 | 28 | 28 | 0 | 0 | 0 |
| `KingVacua/vacua-bridge` | 4 | 5 | 5 | 0 | 0 | 0 |
| `KingVacua/vacua-inbox` | 2 | 2 | 2 | 0 | 0 | 0 |
| `KingVacua/vacua-prompt-library` | 3 | 3 | 3 | 0 | 0 | 0 |
| `KingVacua/vacua-site` | 11 | 17 | 17 | 0 | 0 | 0 |
| **Total** | **122** | **158** | **151** | **7** | **0** | **0** |

## Fix status

No repository has a P83 finding. No repository has more than three findings,
and no repository needed a fix PR in P84. No workflow file in any repository
was changed except the P83 fix to `KingVacua/pre-push-audit`
`.github/workflows/red-runs.yml`, which was merged in PR #229.
