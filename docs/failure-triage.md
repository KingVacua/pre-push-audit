# Failure triage: determine, detect and heal failed runs

Rule P97 (K-106). Tool: `scripts/failure_triage.py`. Tests: `tests/test_failure_triage.py`.

The tool classifies a failed run, a failed pull request check or a broken live-site
response into one fixed class, prints one evidence line matched to a cause entry in
`plans/knowledge/ci-causes.md` (the repo's cause file; there is no `docs/ci-causes.md`),
and prints a plan. With `--heal` it heals only the three safe classes. Everything else
writes a fix brief for a fix chat.

## Classes, cause entries and evidence

| Class | Cause entry | One evidence signature |
| --- | --- | --- |
| `flake-timing` | K-76 | Timing or transient log line, or a run already recorded in `plans/knowledge/flakes.json` with a later green run on the same commit; a known-flake ledger row overrides a `state=STALE` line |
| `missing-tool` | K-3 | `command not found`, `No module named`, `Cannot find module`, missing executable or package |
| `missing-secret` | K-94 | `secret ... not set`, `Input required and not supplied`, `No token in ...`; the output names the exact secret for Jermont and never reads or prints its value |
| `permission` | K-101 | `GH006: Protected branch update failed`, `Resource not accessible`, `403`, `permission denied`, `refusing to allow` |
| `timeout` | K-86 | `The operation was canceled`, `has exceeded the maximum execution time`, `timed out` |
| `dependency-drift` | K-46 | Lockfile, resolver, version or runner-image drift, `No matching distribution`, `requires ... but you have` |
| `oversized-file` | K-106 | `exceeds GitHub's file size limit`, `this exceeds GitHub's file size limit`, `large files` |
| `data-or-db` | K-81 | `state=STALE`, `state=FAILING`, missing row, database or data guard line |
| `real-code` | K-47 | A failing test or assertion, uncaught traceback, or a guard finding that needs a code change |
| `unknown` | none | No signature matches. The tool does not guess and asks for one exact failure line and a new K entry |

Every verdict has `class:`, `cause:`, exactly one `evidence:` line and `plan:`. A missing
secret verdict adds `secret: <NAME> (for Jermont; value never read or printed)` and the
brief adds `for-jermont: set repository secret <NAME> in <owner/name>.`

## Heal boundaries

`--heal` is an explicit opt-in. Without it the tool only reports and writes nothing.

| Class | Heal | Limit |
| --- | --- | --- |
| `flake-timing` | Rerun the failed jobs once through the API | Only attempt 1; never a second rerun; never when the API shows a later successful run on the same head; skipped when the run is already recorded as having a later success |
| `timeout` | Open a pull request that raises that one job's `timeout-minutes` | Never a global timeout; never above 60 minutes (P83); above the cap writes a brief instead |
| `missing-tool` | Open a pull request that adds the recorded install step to the workflow setup before the failing step | Only a workflow file the tool can read; never `main` |
| All other classes | Fix brief only | Missing secret names the exact secret, never its value |

Heal PRs go to a `failure-triage/...` branch; the tool never pushes to `main`. The five
frozen guard-flagged repositories (`KingVacua/VacuaInterval`, `KingVacua/VacuaInterval-Canon`,
`KingVacua/VacuaInterval-GraphicNovel`, `KingVacua/VacuaInterval-RiftWardens`,
`KingVacua/vacua-site`) never heal; they always get a brief.

## Commands

```bash
# classify one saved job log (no token)
python3 scripts/failure_triage.py --repo KingVacua/pre-push-audit --run-id 51729886100 --log-file job.txt

# classify a run through the API and heal if it is one of the three safe classes
GH_TOKEN=... python3 scripts/failure_triage.py --repo KingVacua/Orca --run-id 51581851042 --heal

# check the live site
python3 scripts/failure_triage.py --runtime
```

`--runtime` checks `https://vacuainterval.com/` (HTTP 200), `/pricing` (HTTP 200 and
`$9.77` in the body) and `/fix-log` (HTTP 200). It uses `curl --resolve
vacuainterval.com:443:216.24.57.16` when DNS is odd, classifies a broken response with the
same rules, and exits 1 on a broken route.

## Workflow jobs

`.github/workflows/check-workflows.yml` has two added jobs:

- `pr-failure-preflight` runs on `pull_request` only, on the PR's last commit
  (`HEAD_SHA`), with `actions: read`, `contents: read`, `issues: write` and the built-in
  `${{ github.token }}`. It runs `scripts/failure_triage.py --preflight --comment`,
  classifies failed runs for that commit, and comments the verdict and plan once with
  marker `<!-- failure-triage-preflight -->`. A rerun sees the marker and does not add a
  second comment. It is watch-only and never a required check. The long `check` job skips
  on pull requests.
- `runtime-check` runs on `schedule` only with `contents: read`, and runs
  `scripts/failure_triage.py --runtime`.
- Both jobs have a `timeout-minutes` (15 and 10) and a concurrency group. They skip on
  `push`. The `process-guard` job, the `check` job and `Check for missing secrets and
  variables` (last step) are unchanged.

## Three real proof runs

Each proof uses the job log from the real failed GitHub run, saved from the run archive.
The commands pass the real metadata as flags so the output is complete without a token.

### 1. `KingVacua/Orca` run 51581851042 -> `permission` (K-101)

- Run: https://github.com/KingVacua/Orca/actions/runs/51581851042
- Workflow `Apollyon heartbeat`, job `pulse`, step `Commit refreshed snapshot`,
  event `workflow_dispatch`, 2026-12-24T12:08:41Z, head
  `b75efe45907cfe548b97b1ac910df97ced401546`.
- Command: `python3 scripts/failure_triage.py --repo KingVacua/Orca --run-id 51581851042 --workflow "Apollyon heartbeat" --job pulse --step "Commit refreshed snapshot" --head-sha b75efe45907cfe548b97b1ac910df97ced401546 --log-file Orca_51581851042/0_pulse.txt`

```text
repo: KingVacua/Orca
workflow: Apollyon heartbeat
job: pulse
step: Commit refreshed snapshot
head_sha: b75efe45907cfe548b97b1ac910df97ced401546
run_url: https://github.com/KingVacua/Orca/actions/runs/51581851042
class: permission
cause: K-101
evidence: line 256: 2026-12-24T12:09:02.9111828Z remote: error: GH006: Protected branch update failed for refs/heads/main.
plan: fix brief for the fix chat: add only the missing job scope or, for a protected branch, write through a pull request or the status branch; never force-push main.
```

Heal result: brief only (not one of the three safe classes); no edit to Orca.

### 2. `KingVacua/pre-push-audit` run 51729886100 -> `data-or-db` (K-81)

- Run: https://github.com/KingVacua/pre-push-audit/actions/runs/51729886100
- Workflow `schedule health`, job `Check scheduled workflow health in every contract repo`,
  2026-12-25T05:11Z, head `dd5433ba03d3a9e7650798a3b716c1756b2c2ef6`.
- Command: `python3 scripts/failure_triage.py --repo KingVacua/pre-push-audit --run-id 51729886100 --workflow "schedule health" --job "Check scheduled workflow health in every contract repo" --head-sha dd5433ba03d3a9e7650798a3b716c1756b2c2ef6 --log-file pre-push-audit_51729886100/0_Check scheduled workflow health in every contract repo.txt`

```text
repo: KingVacua/pre-push-audit
workflow: schedule health
job: Check scheduled workflow health in every contract repo
step: unknown
head_sha: dd5433ba03d3a9e7650798a3b716c1756b2c2ef6
run_url: https://github.com/KingVacua/pre-push-audit/actions/runs/51729886100
class: data-or-db
cause: K-81
evidence: line 172: 2026-12-25T07:08:30.2331505Z KingVacua/VacuaInterval .github/workflows/ci-response-events.yml cron='3,18,33,48 * * * *' expected_gap=15m last_run=2026-12-25T03:28:06Z last_success=- state=STALE reason='last run is 3h 40m old, older than 2 expected gaps plus 2h grace (2h 30m)'
plan: fix brief for the fix chat: check the schedule state or database data that produced this line and heal the missing run or bad row; do not loosen the check.
```

Heal result: brief only. The `state=STALE` line is a real stale schedule in
`KingVacua/VacuaInterval`, a frozen repo; the tool does not edit it.

### 3. `KingVacua/pre-push-audit` run 51461655819 -> `flake-timing` (K-76)

- Run: https://github.com/KingVacua/pre-push-audit/actions/runs/51461655819
- Same `schedule health` workflow, 2026-12-23T23:16Z, head `da3d6b8...`; the same
  commit later passed in run https://github.com/KingVacua/pre-push-audit/actions/runs/51463811631,
  and `plans/knowledge/flakes.json` records this run as a known flake.
- Command: `python3 scripts/failure_triage.py --repo KingVacua/pre-push-audit --run-id 51461655819 --workflow "schedule health" --job "Check scheduled workflow health in every contract repo" --head-sha da3d6b8 --log-file pre-push-audit_51461655819/0_Check scheduled workflow health in every contract repo.txt`

```text
repo: KingVacua/pre-push-audit
workflow: schedule health
job: Check scheduled workflow health in every contract repo
step: unknown
head_sha: da3d6b8
run_url: https://github.com/KingVacua/pre-push-audit/actions/runs/51461655819
class: flake-timing
cause: K-76
evidence: line 156: 2026-12-23T23:17:07.8425726Z KingVacua/Orca .github/workflows/heal-schedules.yml cron='1,31 * * * *' expected_gap=30m last_run=2026-12-23T18:55:18Z last_success=2026-12-23T18:55:18Z state=STALE reason='last run is 4h 21m old, older than 2 expected gaps plus 2h grace (3h)'
plan: rerun the failed jobs once with the API; if the rerun fails again the class is wrong, so hand the exact evidence line and run link to the fix chat.
```

Heal result: the class is `flake-timing`, but the ledger shows a later green run on the
same commit, so the heal is skipped (a rerun is not needed) and the plan is reported.
This proves the known-flake override beats the `state=STALE` signature.

## Live site check, 2026-12-25

`python3 scripts/failure_triage.py --runtime` exits 1 with this real output:

```text
PASS https://vacuainterval.com/: status 200
FAIL https://vacuainterval.com/pricing: status 404 (expected 200 with $9.77)
  class: real-code
  cause: K-47
  evidence: pricing returned HTTP 404 (expected 200 with $9.77)
  plan: fix brief for the fix chat: restore the live route or response on a branch of the site repo, then rerun the runtime job (never edit vacua-site from this repo).
PASS https://vacuainterval.com/fix-log: status 200
```

This is a real break: the root is healthy and `/fix-log` is healthy, but `/pricing`
returns HTTP 404 and does not contain `$9.77`. `KingVacua/vacua-site` is one of the five
frozen guard-flagged repositories, so this change did not edit it. The `runtime-check`
job runs on the twice-daily schedule only; `push` runs skip it. It will stay red on the
next schedule until the site owner restores `/pricing` in a branch of the site repo.

## Unknown class

If no signature matches, the verdict is `class: unknown`, no K entry is claimed, and the
plan asks for one exact failure line and a new K entry in `plans/knowledge/ci-causes.md`
before retrying. The tool never guesses a cause to make a run look handled.

## Cause and prevention entry

Rule P97 and K-106 are registered in `README.md`, `reports/guard-breaks-2026-12-17.md`,
`scripts/knowledge_check.py` (`EXTERNAL_SCRIPT_RULES`), `docs/OPERATIONS.md` and
`plans/knowledge/ci-causes.md`.
