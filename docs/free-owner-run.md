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
   total cap and one per-account cap per Minneapolis day. Both caps are in
   `config/free-owner-run.json`. A fork run that is allowed says plainly in
   the report that the run counted against the upstream repository. A request
   over any limit is refused with one clear `Refused:` line. A refusal exits
   nonzero, writes no report and adds no record. It is never shown as a pass.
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
   both daily caps. The report carries the customer watermark and never prints
   registered trade secret strings.
6. Append one hash-chained JSON line to `free-runs/audit.jsonl` with the
   repository, repository id, family id, family repository, account, commit
   or `no-commit` marker, Minneapolis date, result, counter, day count,
   Minneapolis time and exact UTC time. The store is append-only and never
   holds repository code. The workflow commits that line to `main`.
7. Show the report in the run summary and keep it in the run as the
   `free-audit-report` artifact.

## Safety limits

All limits are in `config/free-owner-run.json`:

| Setting | Default | Effect |
| --- | --- | --- |
| `daily_cap` | 10 | Free runs per Minneapolis day, all accounts together. |
| `account_daily_cap` | 2 | Free runs per GitHub account per Minneapolis day. |
| `max_repo_kb` | 102400 | Repository size from GitHub metadata, in KB (100 MiB). |
| `max_file_bytes` | 1048576 | Any one file larger than 1 MiB is refused before it is read. |
| `max_total_bytes` | 20971520 | All regular files together, 20 MiB. |
| `max_files` | 5000 | Regular files in the checkout. |
| `max_tree_depth` | 32 | Folder levels below the checkout root. |
| `wall_seconds` | 120 | Whole-run wall-clock limit. |
| `step_seconds` | 60 | One clone or step limit. |

A repository over a size, file or tree limit stops with a plain `Refused:`
line before it can burn the runner. A run that hangs stops at `wall_seconds`
and writes the report with `Result: FAIL` and the time-limit cause. It still
writes the honest result it ends on.

The free run never reads outside the cloned folder. A symlink that points
outside the checkout, a path with `..`, a broken workflow symlink and a binary
blob named like a workflow are skipped or recorded as a finding. They are
never followed. A workflow symlink or binary workflow file ends with
`Result: FAIL` and a plain workflow-audit finding, not a crash. The 24-hour
repository-family rule and both daily caps are enforced against the
hash-chained record store. If the fork parent chain cannot be confirmed, the
run is refused instead of giving the fork a fresh slot.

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
`--config` to change those paths.

## Open questions

- Private repository intake stays open. This free path is public-repository
  only and refuses private repositories.
- Jermont confirmed the default safety limits above, the static-only free run,
  and that an empty repository run counts toward the daily caps with a
  `no-commit` record marker. The paid room keeps the build and test attempt.
- Jermont's paid cost limit stays open. The caps in
  `config/free-owner-run.json` are safety limits for the free path, not the
  paid cost limit; change `daily_cap` or `account_daily_cap` when he sets it.
