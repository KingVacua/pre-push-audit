# Free owner run

A public repository owner can ask for one free audit on the current default
branch head. The free result is the real room result, not a teaser.

## What a free run does

1. Read the repository metadata with no token. A private repository or a
   repository that cannot be confirmed as public is refused with one clear
   `Refused:` line that says public repositories only.
2. Resolve the current head commit of the repository's default branch.
3. Pass the gate. The gate allows one free run per repository in 24 hours,
   keyed by the numeric repository id, and one total cap per Minneapolis day.
   The default cap is in `config/free-owner-run.json`. A request over either
   limit is refused with one clear `Refused:` line. A refusal exits nonzero,
   writes no report and is never shown as a pass.
4. Clone the public repository at the pinned default branch head into a fresh
   temporary folder with no write token. It runs the same checks as the paid
   sandbox room: inventory, defusion, workflow audit, dependency audit when a
   Python requirements file exists, and a Python build and test attempt. Any
   other stack is reported as out of scope, as in the paid room.
5. Write `free-report.md` with the full result, never a cut-down list. Each
   finding says what failed, where it starts, the cause in plain words and the
   smallest fix. A passing repository gets `Result: PASS`. The report carries
   the customer watermark and never prints registered trade secret strings.
6. Append one hash-chained JSON line to `free-runs/audit.jsonl` with the
   repository, repository id, commit, Minneapolis date, result, counter, day
   count, Minneapolis time and exact UTC time. The store is append-only and
   never holds repository code. The workflow commits that line to `main`.
7. Show the report in the run summary and keep it in the run as the
   `free-audit-report` artifact.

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
- Jermont's paid cost limit stays open. The daily cap in
  `config/free-owner-run.json` is a safety limit for the free path, not the
  paid cost limit; change `daily_cap` when he sets that limit.
