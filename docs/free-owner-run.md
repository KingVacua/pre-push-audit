# Free owner run

A public repository owner can ask for one free audit on the current default
branch head. The free result is the real room result, not a teaser.

## What a free run does

1. Read the repository metadata with no token. A private repository or a
   repository that cannot be confirmed as public is refused with one clear
   `Refused:` line that says public repositories only.
2. Resolve the current head commit of the repository's default branch.
3. Pass the gate. The gate allows one free run per repository family in 24
   hours. A repository family is the upstream repository and all its forks.
   The run finds the family by following the GitHub fork parent chain to the
   numeric id of the upstream repository. It does not use the fork name, so a
   renamed fork still matches the upstream. The gate also allows at most one
   total cap and one per-account cap per Minneapolis day, plus rolling 7-day
   caps for each repository family and each account. The caps are in
   `config/free-owner-run.json`. The weekly windows use each record's exact UTC
   timestamp and Minneapolis time beside it, so midnight does not reset them.
   A record outside the window does not count. A fork run that is allowed says
   plainly in the report that the run counted against the upstream repository.
   A request over any limit is refused with one clear `Refused:` line that
   names the limit, the account or family, and when the oldest run in the
   window drops out. A refusal exits nonzero and writes no report. It appends a
   record line with the `refused` marker and a short reason code, and is never
   shown as a pass.
4. Clone the public repository at the pinned default branch head into a fresh
   temporary folder with no write token. The free run treats the repository as
   untrusted input. It builds a bounded, symlink-free copy of the checkout and
   only parses files: inventory, static hostile-content scan, workflow rules
   and dependency names. It never runs repository code, build files, tests,
   scripts, hooks, package installs or subprocesses from the audited
   repository. The paid room alone runs the Python build and test attempt.
5. Write `free-report.md` with the full result, never a cut-down list. Each
   finding says what failed, where it starts, the cause in plain words and the
   smallest fix. A passing repository gets `Result: PASS`. A repository with
   no workflows, an empty repository and an archived repository each end in a
   clear `Result:` line, never a crash. An empty repository gets a `Result:`
   line and one record line with the `no-commit` marker, so it counts toward
   the daily and weekly caps. The report carries the customer watermark and
   never prints registered trade secret strings.
6. Append one hash-chained JSON line to `free-runs/audit.jsonl` with the
   repository, repository id, family id, family repository, account, commit
   or `no-commit` marker, Minneapolis date, result, counter, day count,
   Minneapolis time and exact UTC time. A gate refusal appends a separate
   line with `refused: true`, `result: refused`, a short `reason_code` and the
   commit marker `not-run`. The store is append-only and never holds
   repository code. The workflow commits the line to `main`.
7. Show the report in the run summary and keep it in the run as the
   `free-audit-report` artifact.

## Safety limits

All limits are in `config/free-owner-run.json`:

| Setting | Default | Effect |
| --- | --- | --- |
| `daily_cap` | 10 | Free runs per Minneapolis day, all accounts together. |
| `account_daily_cap` | 2 | Free runs per GitHub account per Minneapolis day. |
| `family_weekly_cap` | 15 | Allowed runs per repository family in any rolling 7-day window. |
| `account_weekly_cap` | 6 | Allowed runs per GitHub account in any rolling 7-day window. |
| `max_repo_kb` | 102400 | Repository size from GitHub metadata, in KB (100 MiB). |
| `max_file_bytes` | 1048576 | Any one file larger than 1 MiB is refused before it is read. |
| `max_total_bytes` | 20971520 | All regular files together, 20 MiB. |
| `max_files` | 5000 | Regular files in the checkout. |
| `max_tree_depth` | 32 | Folder levels below the checkout root. |
| `wall_seconds` | 120 | Whole-run wall-clock limit. |
| `step_seconds` | 60 | One clone or step limit. |

The checker `python3 scripts/check_caps_drift.py . --repo-name KingVacua/pre-push-audit`
compares every cap number in the current docs and in `tests/test_free_owner_run.py`
with `config/free-owner-run.json` (rule P117, K-196).

A repository over a size, file or tree limit stops with a plain `Refused:`
line before it can burn the runner. A run that hangs stops at `wall_seconds`
and writes the report with `Result: FAIL` and the time-limit cause. It still
writes the honest result it ends on.

The free run never reads outside the cloned folder. A symlink that points
outside the checkout, a path with `..`, a broken workflow symlink and a binary
blob named like a workflow are skipped or recorded as a finding. They are
never followed. A workflow symlink or binary workflow file ends with
`Result: FAIL` and a plain workflow-audit finding, not a crash. The 24-hour
repository-family rule, the daily caps and the rolling weekly caps are
enforced against the hash-chained record stream. If the fork parent chain
cannot be confirmed, the run is refused instead of giving the fork a fresh
slot.

## Refusal records and summary

Gate refusals add a record line with these short reason codes:

- `family_24h`: the repository family had a run in the last 24 hours.
- `daily_cap`: the total Minneapolis-day cap is full.
- `account_daily_cap`: the account's Minneapolis-day cap is full.
- `family_weekly_cap`: the family's rolling 7-day cap is full.
- `account_weekly_cap`: the account's rolling 7-day cap is full.
- `bad_record_time`: a record has a time in the future, so the store is not trusted.

A refusal line has `refused: true`, `result: refused`, `commit: not-run` and
one of these reason codes. It never creates a report. A line with
`result: refused` or a refusal-looking commit but no valid marker is rejected,
so a refusal cannot be counted as an allowed run. Print a plain daily summary
from the record file:

```sh
python3 scripts/free_run_summary.py --store free-runs/audit.jsonl
```

Each line shows the Minneapolis day, allowed count, refusal count by reason,
and the accounts with more than 3 refusals on that day. Refused lines are
reported separately and are never counted as allowed runs.

The gate and the summary verify every record line, not only the last one. A
broken hash link, a truncated line, a missing or invalid date, or a bad UTC
time is reported with the line number and makes the gate refuse. It is never
skipped and never lowers the count. Duplicate allowed lines for one run count
once, using the `run_id` when present or the run fields when it is absent; if
two duplicate lines have different times, the later time is kept so the run
cannot slip out of the window. A record with a future UTC time is refused
with `bad_record_time`; a future `date` label beside an in-window UTC time
still counts in the rolling window. A record with no valid date is refused.

## Honest route to the paid watch

The free report names the causes it found and says plainly that the paid watch
checks the repository every month and keeps these causes from coming back. It
never advertises a result and never promises a number of failures prevented.
A passing report says the watch checks the repository every month so causes do
not come back. Starting the paid watch is a separate decision and is not part
of the free run.

## Run by hand

Use the `free owner run` workflow (`.github/workflows/free-owner-run.yml`,
`workflow_dispatch`) with the repository as `owner/repo`. For the command line:

```sh
python3 scripts/free_owner_run.py --repository owner/repo
```

The run reads `config/free-owner-run.json` and writes `free-runs/audit.jsonl`
and `free-report/free-report.md` by default. Use `--store`, `--out-dir` and
`--config` to change those paths. A refused run writes the refusal record line
to the store and no report.

## Open questions

- Private repository intake stays open. This free path is public-repository
  only and refuses private repositories.
- Jermont confirmed the default safety limits above, the static-only free run,
  that an empty repository run counts toward the caps with a `no-commit`
  record marker, that account means the repository owner account, and that the
  daily per-account cap stays 2. The paid room keeps the build and test attempt.
- Jermont set the rolling weekly caps to 15 for a family and 6 for an account.
- Jermont's paid cost limit stays open. The caps in
  `config/free-owner-run.json` are safety limits for the free path, not the
  paid cost limit; change `daily_cap`, `account_daily_cap`,
  `family_weekly_cap` or `account_weekly_cap` when he sets it.
