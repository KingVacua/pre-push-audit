# Schedule health and rule P61

`scripts/schedule_health.py` makes a dead or always-failing scheduled workflow loud. A scheduled workflow can stop running, or fail every time, while nothing else reports it: the uptime sweep only sees runs that exist. P61 reads every workflow with an `on: schedule:` cron in the 18 contract repositories through the GitHub API, read-only, and checks its run history on `main`.

P61 reuses `schedule_map`'s one cron expansion. `schedule_health.expected_gap_minutes()` calls `schedule_map.parse_cron()` and `schedule_map.expand_field()`; it does not copy the expansion logic. P17 and P60 are unchanged.

## States

Each scheduled workflow gets one plain line with its repository, workflow file, cron, expected gap, last run time, last success time and state:

- `OK`: a run happened within 2 expected gaps and the last 3 runs are not all failed.
- `STALE`: no run happened within 2 expected gaps. The line names how old the last run is.
- `FAILING`: the last 3 runs all failed (`failure`, `timed_out` or `startup_failure`).
- `NEVER RAN`: the workflow has no run on `main`.
- `UNKNOWN`: the list-runs API call failed or its response could not be read. The plain line names the error.

A workflow with no `schedule:` trigger, such as a manual-only workflow, is excluded. A workflow whose cron or YAML cannot be parsed prints one plain line and never crashes. P61 does not edit any repository, workflow or run.

## API calls

For workflow discovery, P61 uses `schedule_map`'s bounded repository tarball call, one per repository with a 30 second timeout and 32 MiB cap. For each scheduled workflow history it makes one bounded list-runs call on `main`:

- `per_page=5` and no pagination;
- a small timeout of 10 seconds;
- one short retry with a 0.5 second pause for HTTP 429, 500, 502, 503, 504 or a network error;
- a plain line when the final call fails.

The client reads `GH_TOKEN`, then `GITHUB_TOKEN`, from the environment and sends it in the `Authorization` header, never in the URL. `.github/workflows/schedule-health.yml` runs the scan with the repository's built-in `GITHUB_TOKEN`; no new secret is needed. The canonical checker `scripts/check_all.py` also runs P61 on each checkout when a token is available, and skips the API when neither token is set.

## Output and exit codes

Example plain lines:

```text
KingVacua/example .github/workflows/nightly.yml cron='0 11 * * *' expected_gap=1d last_run=2026-12-20T11:00:00Z last_success=2026-12-20T11:00:00Z state=OK
KingVacua/example .github/workflows/quiet.yml cron='0 11 * * *' expected_gap=1d last_run=2026-12-17T11:00:00Z last_success=2026-12-17T11:00:00Z state=STALE reason='last run is 3d old, older than 2 expected gaps (2d)'
KingVacua/example .github/workflows/broken.yml cron='*/15 * * * *' expected_gap=15m last_run=2026-12-20T11:50:00Z last_success=2026-12-20T11:05:00Z state=FAILING reason='last 3 runs all failed'
KingVacua/example: P61 .github/workflows/bad.yml cannot parse workflow schedule: bad step '0' in minute field
```

The plain output prints one line per scheduled workflow, one line per unparsable workflow or cron, one line per repository API error, then one summary line with the scheduled workflow count and state counts. A workflow with an unparsable cron prints no workflow line and is counted as a parse error.

The exit code is 0 only when every scheduled workflow is `OK` and there are no parse or API errors. It is 1 for any `STALE`, `FAILING`, `NEVER RAN`, `UNKNOWN`, parse error or API error, and 2 for a usage or contract error.

`--json` prints one object for the ledger with `schema_version`, `rule` (`P61`), `cause` (`K-80`), `generated_at`, `repos` and `summary`. Each workflow entry has repo, workflow, cron, expected gap in minutes and text, last run time, last success time, state, reason and the checked runs. `--repo owner/name` scans one repository through the API. A positional checkout path scans one local checkout's workflow files and still uses the API for run history.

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

`tests/fixtures/schedule_health/` holds recorded fixtures for `ok`, `stale`, `failing`, `never_ran`, `api_error`, `manual_only` and `unparsable_cron`. `tests/test_schedule_health.py` covers all seven, the expected gap through `schedule_map`, the list-runs request size and timeout, the short retry, and the canonical checker wiring.

`scripts/check_all.py` runs P61 when a token is available. `.github/workflows/schedule-health.yml` runs the full 18-repository scan every day at 13:41 UTC (07:41 America/Chicago) and by hand, using the built-in token. The rule is in the README P rule table, the nightly workflow checker comments and the guard break report. The cause entry is K-80 in `plans/knowledge/ci-causes.md`.
