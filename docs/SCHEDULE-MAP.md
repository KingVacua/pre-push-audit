# Schedule map and rule P60

`scripts/schedule_map.py` catches workflow schedule clashes across all 18 contract repositories before a pull request exists. It reads every `.github/workflows/*.yml` and `*.yaml` file through the GitHub API, read-only, with one bounded tarball call per repository. The timeout is 30 seconds and the archive size cap is 32 MiB, matching the small bounded request style used by `scripts/pr_preflight.py`.

P60 expands each cron line into its UTC `(hour, minute)` firing pairs. It handles `*`, comma lists, ranges and step values. It validates all five cron fields and ignores the date fields when building the minute set, so a pair of schedules that share a clock minute on different day fields is still a clash. P17 stays unchanged: P17 works on one checkout and its day window, while P60 adds the ecosystem-wide map and the before-PR view.

P60 and `scripts/pr_preflight.py` share one implementation. `scripts/pr_preflight.py` imports `schedule_map.scan_local_repo()`, which calls the same `scan_repo()` function that P60 uses for cron expansion, parse errors and clash detection. That is one code path, not a copy.

## Pull request preflight

Before merge, `scripts/pr_preflight.py` scans fresh `main` and the PR scratch tree with `schedule_map.scan_local_repo()`. It compares the two scans and reports only schedule problems the PR adds or moves. A PR that adds or moves a cron so two workflows fire at the same `(hour, minute)` is one plain finding that names the repository, PR, both workflow files, the minute and both cron lines:

```text
KingVacua/example#42: P60 .github/workflows/heartbeat.yml (cron: 2,17,32,47 * * * *) and .github/workflows/schedule-reliability.yml (cron: 17 6 1 * *) clash at 06:17 UTC
```

A PR that removes a clash is not a finding. A PR that moves a cron to a free minute is not a finding. A PR that touches a workflow with no cron is unchanged. A PR with an unparsable cron prints a plain line such as `repo#PR: P60 .github/workflows/bad.yml cannot parse workflow schedule: ...` and never crashes. The preflight reports new P60 schedule problems in this plain shape instead of duplicate P60 lines; canonical P60 still runs unchanged in `scripts/check_all.py`. The preflight stays read-only on other repositories.

## Commands

Scan all 18 contract repositories through the API:

```sh
python3 scripts/schedule_map.py
python3 scripts/schedule_map.py --contract contract/contract.json --json
```

Scan one repository through the API:

```sh
python3 scripts/schedule_map.py --repo KingVacua/Orca
python3 scripts/schedule_map.py --repo KingVacua/Orca --json
```

Scan one local checkout without an API call (also used by `scripts/check_all.py` for P60):

```sh
python3 scripts/schedule_map.py . --repo-name KingVacua/pre-push-audit
```

## Output and exit codes

The plain output prints:

- one plain line for each unparsable workflow file, naming the repository, the file and the parse error;
- one plain line for each API failure, naming the repository and the error;
- one plain line per clash with the repository, the two workflow files, the minute in UTC and the cron text;
- a per-repository busiest-minute table with the busiest UTC minute, the number of workflows at that minute and the file names;
- one summary line with the clash, parse error, API error and repository counts.

Example clash line:

```text
KingVacua/example: .github/workflows/a.yml and .github/workflows/b.yml clash at 06:17 UTC (cron: 2,17,32,47 * * * * | 17 6 1 * *)
```

Example shared-cron line:

```text
KingVacua/example: .github/workflows/a.yml and .github/workflows/b.yml clash at 04:05 UTC (shared cron: 5 4 * * *)
```

The script skips nothing silently. A file that cannot be parsed or a repository whose archive cannot be read prints a plain line and makes the run fail. The exit code is 0 only when there are no clashes, parse errors or API errors; it is 1 for clashes or errors and 2 for a usage or contract error.

`--json` prints one object for the ledger with `schema_version`, `rule` (`P60`), `cause` (`K-79`), `repos` and `summary`. Each repository entry has its workflow count, clashes, busiest minute, full minute map, parse errors and `error` when the API call failed. Repositories are never edited or written.

## Wiring in the canonical checker

`scripts/check_all.py` runs P60 locally on every checkout it checks, so the twice-daily `workflow checker` runs P60 for all 18 repositories through its `Check every repository` loop. `tests/test_schedule_map.py` runs in the existing `Test the checker` step and covers a clash, a clean repository, a step value, a range, an unparsable file and an API failure. `tests/test_pr_preflight.py` covers the shared preflight check: an added clashing minute, a fixed clash, a cron moved to a free minute, a workflow with no cron, an unparsable cron, and the existing preflight fixtures. The rule is listed in the README P rule table and the guard break report. The cause entry is K-79 in `plans/knowledge/ci-causes.md`.

The first live run on 2026-12-20 found 1 clash across the 18 contract repositories: in this repository, `.github/workflows/heartbeat.yml` and `.github/workflows/schedule-reliability.yml` shared 06:17 UTC. `schedule-reliability.yml` moved to `18 6 1 * *` so the map is clean. No other repository's workflows were edited.
