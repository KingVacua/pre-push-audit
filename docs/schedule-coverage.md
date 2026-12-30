# Schedule coverage audit

`scripts/schedule_coverage_audit.py` finds every scheduled workflow in the
contract repositories and reports the gaps in one table. It is read-only. It
never edits another repository, a workflow, a run or an issue.

## What the audit covers

For every repository in `contract/contract.json` it reads every workflow file
at `.github/workflows/`. A workflow with an `on: schedule:` trigger is
recorded with:

- repository, workflow file and workflow name;
- every cron string, a plain-English reading and the next fire time in
  America/Chicago;
- every job name and its `timeout-minutes` value when set;
- whether `workflow_dispatch` is also present, so a human can run it;
- the newest run on `main` from the GitHub API when the API answers: run id,
  conclusion and `created_at`.

The cron reader reuses `schedule_map.expand_field()` for the five fields. It
handles `*`, comma lists, ranges and step values, the day-of-month/day-of-week
OR rule, and converts the next UTC firing time to America/Chicago with the
standard library `zoneinfo` timezone data. The four checked examples are:

| Cron | Plain reading | Next fire in America/Chicago |
| --- | --- | --- |
| `0 9 * * *` | every day 03:00 CT | the next 09:00 UTC |
| `*/30 * * * *` | every 30 minutes | the next half-hour boundary |
| `10,40 7-22 * * *` | every day at minutes 10 and 40, 01:10 to 16:40 CT | the next :10 or :40 |
| `25 9,12,15,18,21 * * *` | every day at 03:25, 06:25, 09:25, 12:25 and 15:25 CT | the next listed hour at :25 |

Cron expressions are in UTC, as GitHub Actions reads them. The plain reading
shows the local Chicago time of the next firing window; daylight saving time
changes the local hour by one.

## Gap rules

### Hard gaps (fail `--check`)

1. **Unparsable cron**: a cron string is not valid five-field cron syntax, or
   `on.schedule` has no cron line, or the workflow YAML cannot be read.
2. **No newest run on main in the last 7 days**: the API returns no run for the
   workflow, or its newest run on `main` is older than 7 days.
3. **Job with no timeout-minutes, or a timeout above 60**: any job in the
   scheduled workflow has no plain integer `timeout-minutes` value, a value below
   1, or a value above 60 (the P83 limit).
4. **Newest run is for another workflow**: the API run path does not match the
   workflow file, even when the workflow names are the same.
5. **Schedule removed since the snapshot**: `data/schedule-coverage.json` lists
   a scheduled workflow or cron that the live scan no longer finds. A workflow
   that quietly drops its `on: schedule:` block is a hard gap.

### Soft gaps (printed and listed, do not fail `--check`)

1. **No `workflow_dispatch`**: a human cannot start the workflow by hand.
2. **Less often than weekly**: the shortest gap between cron firings is more
   than 7 days (for example a monthly run).
3. **Newest run failed**: the newest run on `main` ended with `failure`,
   `timed_out` or `startup_failure`.
4. **Added since the snapshot**: a scheduled workflow or cron is not in
   `data/schedule-coverage.json`. The run prints the added workflow and tells you
   to run with `--write-snapshot`.

An API read error is shown in the table as `API error: ...` and counted on the
summary line; it is not treated as a missing run because the run history was
not read.

## Snapshot and soft gap review

`data/schedule-coverage.json` is the committed snapshot. It lists every found
scheduled workflow with its repo, workflow file and crons. Each audit run reads
this file and compares it with the live scan:

- A workflow or cron in the snapshot that is gone is a hard gap. A job that
  quietly stopped being scheduled must fail `--check`.
- A workflow or cron that is not in the snapshot is printed as an added
  schedule. The run prints a `--write-snapshot` flag so you can review and
  record it.
- Only `--write-snapshot` writes the snapshot. A normal report or `--check` run
  never changes it.

Each run also rewrites `docs/schedule-gaps.md` with one row per soft gap. A row
names the repo, the workflow file, the gap kind, and what fixing it means. The
file is generated output and is never edited by hand, so it cannot go stale.

A scheduled workflow in this repo must keep its `workflow_dispatch` trigger.
Rule P116 (`scripts/check_scheduled_dispatch.py`) runs inside `scripts/check_all.py`
and fails when any workflow has an `on: schedule:` trigger without
`workflow_dispatch`.

## How to read the output

Report mode prints one summary line, then one Markdown table. Rows with hard
gaps sort first, then rows with soft gaps, then clean rows.

```text
Schedule coverage: <count> scheduled workflows across <repos> repos; <hard> hard gaps, <soft> soft gaps; snapshot: <added> added, <removed> removed.
| Repo | Workflow | Name | Cron (plain; next fire CT) | Jobs (timeout-minutes) | Dispatch | Newest run on main | Gaps |
```

Each gap cell starts with `H:` for a hard gap or `S:` for a soft gap. `-` means
no gap. Report mode always exits 0. `--check` exits 1 only when at least one
hard gap exists; it exits 2 on a usage or contract error. `--json` prints the
same report as one object.

## How to fix each gap kind

- **Unparsable cron**: fix the cron string in the workflow file, keep five
  space-separated fields, and keep the minute in 0-59, hour in 0-23, day in
  1-31, month in 1-12 and weekday in 0-7. Run the audit locally to confirm the
  plain reading.
- **No newest run on main in the last 7 days**: open the workflow in Actions,
  start one run with `workflow_dispatch` if present, and check whether the
  schedule is active. GitHub disables a scheduled workflow after 60 days
  without repository activity; keep the keepalive file current. If the
  workflow is monthly, this hard rule still applies, so add a `workflow_dispatch`
  run or a weekly check as appropriate.
- **Job with no timeout-minutes, or a timeout above 60**: add or lower
  `timeout-minutes: <1-60>` on the job. The repository already requires 1 to 60
  minutes on every job with steps (rule P83).
- **Newest run is for another workflow**: give the workflow a unique name and
  path, then check its own run history. The audit matches runs by workflow file,
  not by the display name.
- **Schedule removed since the snapshot**: restore the `on: schedule:` block and
  the cron from `data/schedule-coverage.json`. Only run `--write-snapshot` after
  you decide the removal is intended.
- **Added since the snapshot**: review the new workflow or cron, then run the
  audit with `--write-snapshot` and commit `data/schedule-coverage.json`.
- **No `workflow_dispatch`**: add `workflow_dispatch:` under `on:` so a human
  can start the workflow.
- **Less often than weekly**: keep the monthly schedule if intended, and know
  that the audit will list this soft gap every week. If the workflow needs
  weekly proof that it works, add a weekly trigger or a manual check.
- **Newest run failed**: open the run, read the failed job log, fix the cause
  and rerun. Do not hide the failure.

## Commands

```sh
# Report all contract repositories through the GitHub API (report mode, exit 0)
python3 scripts/schedule_coverage_audit.py

# Same scan in CI mode: exit 1 on a hard gap
python3 scripts/schedule_coverage_audit.py --contract contract/contract.json --check

# Use local contract clones for workflow files, API for newest runs
python3 scripts/schedule_coverage_audit.py --clones clones --check

# One repository, or JSON output
python3 scripts/schedule_coverage_audit.py --repo KingVacua/Orca
python3 scripts/schedule_coverage_audit.py --json

# Update the committed snapshot after reviewing added schedules (local checkout)
python3 scripts/schedule_coverage_audit.py --clones clones --write-snapshot
```

The audit reads `GH_TOKEN` or `GITHUB_TOKEN` from the environment when set and
sends it in the `Authorization` header, never in the URL. `.github/workflows/schedule-coverage.yml`
runs the audit in `--check` mode every Thursday at 08:19 UTC (02:19
America/Chicago) and by hand, with the built-in token and no new secret.

## Fixtures and tests

`tests/fixtures/schedule_coverage/` holds a clean scheduled workflow, fixtures
for each hard and soft gap kind, and one workflow holding the four checked
cron lines. `tests/test_schedule_coverage.py` runs the scan with a stubbed API
call, so it needs no network. It locks the four cron readings and next Chicago
times, the clean case, every gap kind, the report-mode exit 0, the `--check`
exit 1 on hard gaps, the `--check` exit 0 on soft-only gaps, the printed API
error line, the snapshot flag, and the regenerated review file. Three break
tests copy a fixture, break it on purpose, and prove the audit names the right
workflow file and gap kind: a dropped `schedule:` block between two scans, a
huge `timeout-minutes`, and a newest run from a different workflow with the
same name. `tests/test_scheduled_dispatch.py` breaks the P116 dispatch guard.
