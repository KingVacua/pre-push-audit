# Schedule health and rule P61

`scripts/schedule_health.py` makes a dead or always-failing scheduled workflow loud. A scheduled workflow can stop running, or fail every time, while nothing else reports it: the uptime sweep only sees runs that exist. P61 reads every workflow with an `on: schedule:` cron in the 18 contract repositories through the GitHub API, read-only, and checks its run history on `main`.

P61 reuses `schedule_map`'s one cron expansion. `schedule_health.expected_gap_minutes()`, `last_scheduled_before()` and the grace rules call `schedule_map.parse_cron()` and `schedule_map.expand_field()`; they do not copy the expansion logic. P17 and P60 are unchanged.

## States

Each scheduled workflow gets one plain line with its repository, workflow file, cron, expected gap, last run time, last success time and state:

- `OK`: a run happened within 2 effective gaps plus grace, and the last 3 runs are not all failed. A weekly workflow that has not reached its first scheduled time since the file landed on `main` is also `OK`. A workflow marked `# State: gated` with a `# Gate:` line is also `OK` when its newest run was `skipped`, because the gate kept the job off and no run is expected until the gate is on; if its last 3 runs all failed, it is still `FAILING`.
- `STALE`: the last run is older than 2 effective gaps plus grace. Grace is 1 hour, but never less than 2 hours for gaps of 1 hour or under. The effective gap is the larger of the cron gap and the median of the three gaps between the four newest runs when at least four readable runs exist. This matches the check to GitHub's observed scheduler cadence: a workflow whose normal runs are 2 to 4 hours apart is not called `STALE` between normal runs, while a 15 minute job that normally runs every 15 minutes, or a dead job with a normal 15 minute history, is `STALE` after 2 hours 30 minutes of silence. A daily job is `STALE` after 2 days 1 hour. The line names how old the last run is and the threshold.
- `FAILING`: the last 3 runs all failed (`failure`, `timed_out` or `startup_failure`).
- `NEVER RAN`: the workflow has no run on `main` and at least one scheduled time has already passed since the workflow file first landed on `main`. P61 computes the last scheduled time before now from the same cron expansion and compares it with the first commit date on `main`. A weekly job that runs on Monday is not `NEVER RAN` before its first Monday.
- `UNKNOWN`: the list-runs or first-commit API call failed or its response could not be read, the expected gap is missing, or a run or first-commit timestamp is in the future (clock skew). The plain line names the error. A missing first commit date is `UNKNOWN`, not `NEVER RAN`.

A workflow with no `schedule:` trigger, such as a manual-only workflow, is excluded. A workflow marked `# State: parked` is skipped with one plain line and is not counted as healthy or stale. A workflow whose cron or YAML cannot be parsed, including an `on: schedule:` trigger with no cron line, prints one plain line and never crashes. P61 does not edit any repository, workflow or run.

## One scan timestamp and the tolerance rule

Every comparison in one scan uses one UTC timestamp taken at the start of the run (`scripts/schedule_health.py` calls `resolve_now()` once at the entry point). That timestamp is used for the expected gap window, the last scheduled time, the run and first-commit future check, the run age, the stale threshold and the `generated_at` field in the JSON report. The tolerance rule is explicit in the code: a run or first-commit timestamp up to `FUTURE_TOLERANCE_MINUTES = 1` minute after the scan start is accepted as the scan instant, and a later timestamp is `UNKNOWN` clock skew. The `STALE` boundary adds no tolerance, so a last run exactly at the threshold is `OK` and only a strictly older run is `STALE`.

The run history is live. A red scan can be followed by a green rerun of the same commit after a scheduled run or a healer dispatch lands between the two attempts; that is a change in the external run history, not a code change. Before calling it a flake, compare the red line's `last_run` with the healer run times and the rerun's `last_run` (K-167, K-171).

## API calls

For workflow discovery, P61 uses `schedule_map`'s bounded repository tarball call, one per repository with a 30 second timeout and 32 MiB cap. For each scheduled workflow history it makes one bounded list-runs call on `main`:

- `per_page=5` and no pagination;
- a small timeout of 10 seconds;
- one short retry with a 0.5 second pause for HTTP 429, 500, 502, 503, 504 or a network error;
- a plain line when the final call fails.

An HTTP 403 or 429 refusal is an `UNKNOWN` error with a clear `GitHub API refused the request (HTTP 403); not marked clean or stale` line, never a `STALE` result. When a workflow is `STALE`, P61 also reads the repository's own `heal-schedules.yml` and `self-check.yml` run lists. If one of those healers has a successful run at or after the scan start, P61 rechecks the stale workflow once and forgives that stale snapshot for this scan; a quiet repository with no post-start healer run stays `STALE` (K-167).

Only a workflow with no runs needs its first commit date. P61 makes one bounded commit lookup per workflow file (`GET /repos/<repo>/commits?path=<workflow>&sha=main&per_page=100`, one page, no pagination, 10 second timeout, one short retry) and caches the result or error per repo and workflow file. A failed commit lookup prints a plain `UNKNOWN` line and fails the scan; it is never treated as clean.

The client reads `GH_TOKEN`, then `GITHUB_TOKEN`, from the environment and sends it in the `Authorization` header, never in the URL. `.github/workflows/schedule-health.yml` runs the scan with the repository's built-in `GITHUB_TOKEN`; no new secret is needed. The canonical checker `scripts/check_all.py` also runs P61 on each checkout when a token is available, and skips the API when neither token is set.

## Allow-list

`contract/schedule-health-allow.json` holds known and explained quiet workflows so they do not keep the scan red. Each entry has a repo, a workflow, a state and a one-line reason:

```json
{
  "schema_version": 1,
  "entries": [
    {
      "repo": "KingVacua/vacua-site",
      "workflow": ".github/workflows/live-watch.yml",
      "state": "FAILING",
      "reason": "the site is not live yet"
    }
  ]
}
```

The allowed state must be `STALE`, `FAILING` or `NEVER RAN`. P61 fails an entry with no reason, a duplicate entry, an entry that matches no scheduled workflow in a scanned repository, an entry whose workflow now reports `OK` (healthy), and an entry whose workflow reports a different state. An entry for a repository that is not in the scan is ignored, so `--repo` can check one repository without commenting on allow entries for another.

An entry whose workflow is still broken in the listed state is hidden from the visible state counts and the exit code. Its plain workflow line still prints the real state and reason, and the final summary line names the count hidden and each reason. A workflow line and a workflow record also carry `allowlisted` and `allowlist_reason`. An API error or parse error is never hidden. The file only accepts `schema_version` 1, `about` and `entries`; each entry only accepts the string fields `repo`, `workflow`, `state` and `reason`. An unknown top-level or entry field is a plain allow-list error.

## Output and exit codes

Example plain lines:

```text
KingVacua/example .github/workflows/nightly.yml cron='0 11 * * *' expected_gap=1d last_run=2026-12-20T11:00:00Z last_success=2026-12-20T11:00:00Z state=OK
KingVacua/example .github/workflows/quiet.yml cron='0 11 * * *' expected_gap=1d last_run=2026-12-17T11:00:00Z last_success=2026-12-17T11:00:00Z state=STALE reason='last run is 3d old, older than 2 expected gaps plus 1h grace (2d 1h)'
KingVacua/example .github/workflows/broken.yml cron='*/15 * * * *' expected_gap=15m last_run=2026-12-20T11:50:00Z last_success=2026-12-20T11:05:00Z state=FAILING reason='last 3 runs all failed'
KingVacua/example .github/workflows/weekly.yml cron='30 9 * * 1' expected_gap=7d last_run=- last_success=- state=OK
KingVacua/example: P61 .github/workflows/bad.yml cannot parse workflow schedule: bad step '0' in minute field
KingVacua/example: P61 .github/workflows/new.yml cannot parse workflow schedule: not enough firings in the window to work out an expected gap
```

The plain output prints one line per scheduled workflow, one line per unparsable workflow or cron, one line per repository API error, one line per allow-list error, then one summary line with the scheduled workflow count and visible state counts. The final line always says how many workflows the allow-list hid and why:

```text
Allow-list hid 1 workflow: KingVacua/vacua-site .github/workflows/live-watch.yml FAILING reason='the site is not live yet'
Allow-list hid 0 workflows.
```

The exit code is 0 only when every scheduled workflow is `OK` or hidden by a matching allow-list entry, and there are no parse, API or allow-list errors. It is 1 for any visible `STALE`, `FAILING`, `NEVER RAN`, `UNKNOWN`, parse error, API error or allow-list error, and 2 for a usage or contract error.

`--json` prints one object for the ledger with `schema_version`, `rule` (`P61`), `cause` (`K-80`), `generated_at`, `repos`, `allowlist` and `summary`. Each workflow entry has repo, workflow, cron, expected gap in minutes and text, observed gap in minutes and text, grace, stale threshold, last run time, last success time, first commit time, last scheduled time, state, reason, a `gated` flag, allow-listed flags and the checked runs. `summary` has `hidden_by_allowlist` and `allowlist_errors`, and its state counts exclude hidden workflows. `--repo owner/name` scans one repository through the API. A positional checkout path scans one local checkout's workflow files and still uses the API for run history. `--allow-list PATH` reads another allow-list file.

## Commands

Scan all 18 contract repositories through the API:

```sh
python3 scripts/schedule_health.py
python3 scripts/schedule_health.py --contract contract/contract.json --json
```

Scan one repository through the API:

```sh
python3 scripts/schedule_health.py --repo KingVacua/Orca
python3 scripts/schedule_health.py --repo KingVacua/Orca --json
```

## Fixtures and wiring

`tests/fixtures/schedule_health/` holds recorded fixtures for `ok`, `stale`, `late_within_grace`, `late_outside_grace`, `failing`, `never_ran`, `weekly_not_due`, `api_error`, `manual_only`, `unparsable_cron` and the allow-list cases under `allowlists/` (`no_reason.json`, `healthy.json`, `broken.json`). `tests/test_schedule_health.py` covers every fixture, the expected gap and last scheduled time through `schedule_map`, the stale grace thresholds, the observed-cadence regression (a normal 2-4 hour scheduler gap is `OK`, while a dead 15 minute workflow is still `STALE`), the one-minutes future tolerance and strict stale boundary, the repeated-run stability check that reads the clock once and returns identical JSON for the same input, the one bounded cached commit lookup, the list-runs request size and timeout, the short retry, allow-list behavior and the canonical checker wiring.

`scripts/check_all.py` runs P61 when a token is available. `.github/workflows/schedule-health.yml` runs the full 18-repository scan every day at 16:41 UTC (10:41 America/Chicago) and by hand, using the built-in token. The shared request layer retries HTTP 403 and 429 with backoff and reads `x-ratelimit-remaining` and `retry-after`; after the last retry a 403 still fails with its reason (K-166). The cause entry for the stale external schedules check is K-167, and K-171 records the live-data flake and the one-timestamp tolerance rule, in `plans/knowledge/ci-causes.md`. The rule is in the README P rule table, the nightly workflow checker comments and the guard break report. The cause entry is K-80 in `plans/knowledge/ci-causes.md`.

## Follow-up automations

- **Auto-heal STALE findings.** `scripts/schedule_health.py --auto-heal` dispatches the repository's healer workflow once for each visible `STALE` workflow, usually `.github/workflows/heal-schedules.yml`, or `.github/workflows/self-check.yml` when that is the healer present. Before dispatch it reads the healer's newest run and skips when that run is inside the workflow's expected gap window; a new dispatch is allowed after one expected gap elapses or when a fresh STALE finding appears after a success. Within one scan each repository and target is dispatched once. Each record reports `heal_action`, `heal_target`, `heal_error`, `heal_reason` and `healed_at` in JSON, and one plain line with `heal_action=` when a dispatch was requested or skipped. A missing or blocked token reports one clear failed line for each STALE workflow and dispatches no workflow. The `STALE` state still exits 1. `.github/workflows/schedule-health.yml` runs with `--auto-heal` and uses `secrets.GH_TOKEN` when set, else the built-in token; a token without dispatch permission on the other repository is reported, not hidden.
- **Run appearing mid-scan.** A test changes the run list during one scan and proves every comparison still uses the one start timestamp; a run stamped later than that start is still `UNKNOWN` clock skew until the next scan.
- **Single clock read audit.** `tests/test_audit_single_timestamp.py` parses the audit scripts and fails when one function reads the clock more than once. `contract_plan.state()` now captures one `now` before `messages()` and `generated_at`; `uptime.build_report()` passes its one `now` to each `fetch_status()` call and `build_table()`.
- **External-state reds in the flake ledger.** `scripts/flake_ledger.py` marks `schedule health` rows with `kind: "external-state"`. Code flakes stay in the main table, the 30-day count, the worst-test line and the issue trigger. External-state reds get a separate section in the issue body and a separate summary clause, and they never open the issue alone. Existing `plans/knowledge/flakes.json` rows carry the same `kind`.
- **Automatic workflow discovery.** `schedule_health.py` discovers scheduled workflows from each repository tarball, never from a hand list. A regression test adds a brand-new workflow file to a tarball and proves the scan finds it.
- **Scan timestamp and age in every line.** Every plain line and JSON record carries `scan_time`, `age` and `age_minutes`, taken from the one start timestamp.
- **Next action on STALE lines.** Each non-OK plain line and JSON record carries `next_action`, for example `dispatch .github/workflows/heal-schedules.yml on owner/name` or the workflow URL to open.
- **30-day trend view.** `scripts/schedule_health_trend.py` reads the last 30 days of `schedule health` runs on `main`, counts green, red and per-day `STALE` items from red run logs, and reports recovery time after each red. It writes Markdown and JSON reports, appends one summary line to the step summary, and treats a read failure as a warning so the trend step never makes schedule health flaky. `.github/workflows/schedule-health.yml` runs it with `if: always()` and uploads `reports/schedule-health-trend.md` and `reports/schedule-health-trend.json` as the `schedule-health-trend` artifact.
- **Multi-cron fixture.** `tests/fixtures/schedule_health/multi_cron` holds two cron lines, `9,24,39,54 * * * *` and `7 4 1 * *`; the regression test checks both cron strings and the shorter 15-minute expected gap.
