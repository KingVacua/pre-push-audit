# Pre-Push Audit Gate — VacuaInterval

A Git `pre-push` hook that blocks any push until the repository passes a
six-point audit: merge-conflict state, working-tree cleanliness, branch
divergence against the remote, linters, the local test suite, and optional
Godot headless checks.

Start here when a check goes red: [docs/RUNBOOK.md](docs/RUNBOOK.md) lists every known failure, what to check and what to do. It is generated from `plans/knowledge/ci-causes.md` by `scripts/make_runbook.py`; do not edit it by hand.

The service also has a Repository Organizer with a master switch and one switch per repository, off by default. See [docs/REPOSITORY-ORGANIZER.md](docs/REPOSITORY-ORGANIZER.md) for what it does and how to turn it on and off.

## Status snapshots

`main` is protected. The self-check workflow writes its status snapshots to the
unprotected `status` branch, never to `main`:

- [status/health.json](https://raw.githubusercontent.com/KingVacua/pre-push-audit/status/status/health.json)
- [status/heal.json](https://raw.githubusercontent.com/KingVacua/pre-push-audit/status/status/heal.json)
- [status/health-report.json](https://raw.githubusercontent.com/KingVacua/pre-push-audit/status/status/health-report.json)

See also [status/README.md](status/README.md).

## What it enforces

1. **Merge conflicts** — no merge/cherry-pick/revert in progress, no unmerged
   paths, no leftover conflict markers, and a *trial merge* against the remote
   (`git merge-tree`) that predicts conflicts before you pull.
2. **Working tree** — nothing staged or unstaged. Untracked files warn only.
3. **Divergence** — the pushed branch must not be behind the remote; if it is,
   the hook tells you whether `git pull --rebase` will conflict.
4. **Linters** — `npm run lint`, eslint, prettier, ruff, flake8,
   golangci-lint, `go vet`, and shellcheck — auto-detected, run only against
   the files the push actually carries.
5. **Tests** — `npm test`, `make test`, `pytest`, `go test ./...`, or
   `cargo test`, auto-detected, with a timeout.
6. **Headless Godot checks** — in a repository that has both Godot check
   scripts (`play_through_check.gd` and `guide_drift_check.gd`), runs the
   play-through and play-guide drift checks with a Godot binary from `GODOT_BIN`,
   `godot` or `godot4` on `PATH`. If the scripts or Godot are absent, it records
   a plain skip line and does not fail the push.

Failures print the exact problem plus the command output tail, then block the
push with a per-gate summary table.

## Install

```bash
cd your-repo
/path/to/pre-push-audit/install.sh          # installs .git/hooks/pre-push
./install.sh audit                          # optional: verify with a manual run
```

Any pre-existing `pre-push` hook is backed up, not overwritten
(`install.sh uninstall` restores it). The installer accepts one action per run:
`install` (default), `audit`, `status` or `uninstall`. It refuses extra
arguments, symlinked paths and non-regular files, and it replaces the hook
through a temporary file.

## Manual audit (no push)

```bash
./install.sh audit                          # or: bash hooks/pre-push-audit.sh --check
```

Runs every gate against the current branch and its upstream. Useful in CI —
see `ci-audit.yml` (copy to `.github/workflows/`). `hooks/pre-push-audit.sh`
accepts only `--check` (or `check`) in manual mode and no arguments in hook
mode; any extra argument is refused with one usage error.

## Configure

Copy `.pre-push-audit.conf.example` to `.pre-push-audit.conf` at the repo root
and uncomment what you want to change: enable/disable individual gates, set
timeouts, or point the audit log elsewhere. Environment switches also work for
one-off runs: `PRE_PUSH_AUDIT_SKIP_TESTS=1 git push ...` or
`PRE_PUSH_AUDIT_SKIP_GODOT=1 git push ...`.

## Free owner run

The `free owner run` workflow and `scripts/free_owner_run.py` give one free
static audit for a public repository owner. See
[docs/free-owner-run.md](docs/free-owner-run.md). The run treats the repository
as untrusted input. It only parses files from a bounded, symlink-free copy of
the checkout. It never runs repository code, build files, tests or scripts.

All limits live in `config/free-owner-run.json`:

- `daily_cap`: 10 free runs per Minneapolis day.
- `account_daily_cap`: 2 free runs per GitHub account per Minneapolis day.
- `family_weekly_cap`: 15 allowed free runs per repository family in any rolling 7-day window ending now.
- `account_weekly_cap`: 6 allowed free runs per GitHub account in any rolling 7-day window ending now.
- `max_repo_kb`: 102400 KB (100 MiB) repository size from GitHub metadata.
- `max_file_bytes`: 1048576 bytes (1 MiB) for any one file.
- `max_total_bytes`: 20971520 bytes (20 MiB) for all files in the checkout.
- `max_files`: 5000 files in the checkout.
- `max_tree_depth`: 32 folder levels.
- `wall_seconds`: 120 seconds for the whole run.
- `step_seconds`: 60 seconds for one clone or step.

`python3 scripts/check_caps_drift.py . --repo-name KingVacua/pre-push-audit`
checks that the cap numbers in this README, the operations and service docs,
the free owner guide and `tests/test_free_owner_run.py` still match
`config/free-owner-run.json` (rule P117, K-196).

`python3 scripts/check_generated_drift.py . --repo-name KingVacua/pre-push-audit --check`
checks that generated CI fix data and `docs/RUNBOOK.md` still match
`plans/knowledge/ci-causes.md` (rule P119, K-199).

`python3 scripts/check_date_rollover_guard.py . --repo-name KingVacua/pre-push-audit --clock-rollover`
checks that no test asserts a literal year or ISO date against text production
code derives from the clock, and runs the affected keepalive test with the
clock frozen at `2027-12-31 23:59 UTC` and `2028-01-01 00:01 UTC` (rule P120,
K-200).

`python3 scripts/check_money_filter_guard.py . --repo-name KingVacua/pre-push-audit`
checks that every customer and money script calls the shared `owner_dues` filter
and does not copy its own `EXAMPLE-`, demo or KingVacua skip rule (rule P121,
K-204).

`python3 scripts/check_owner_dues_issue_guard.py . --repo-name KingVacua/pre-push-audit`
checks that `owner_dues.find_existing_issue` treats closed month issues as
existing and `list_issues` requests `state=all`, so a closed `owner-dues:<month>`
issue still blocks a second dues issue (rule P122, K-205).

`python3 scripts/check_owner_dues_billing_guard.py . --repo-name KingVacua/pre-push-audit`
checks that `owner_dues` skips example, demo and KingVacua own-repo folders,
prints the skipped count on every dues issue, keeps the demo marker on index
refresh, and marks KingVacua index entries demo (rule P123, K-206).

`python3 scripts/check_customer_yaml_guard.py . --repo-name KingVacua/pre-push-audit`
checks that the strict workflow YAML reader keeps the valid flow, continuation
and anchor forms, still rejects invalid YAML, the state checker keeps
`strict=True`, and the customer scan keeps the strict state path and its Medium
fallback (rule P124, K-207).

`python3 scripts/check_payment_link_guard.py . --repo-name KingVacua/pre-push-audit`
checks that both payment links come from the one `PAYMENT_LINKS` constant in
`scripts/customers_watch.py`, refuses a hand-written link, the dead old PayPal
address or the PayPal handle in template or report text, and fails loud when a
file cannot be read (rule P125, K-213).

A repository over a size, file or tree limit is refused with a plain
`Refused:` line. A run that hangs stops at `wall_seconds` and writes a report
with `Result: FAIL` and the cause. A repository with no workflows, an empty
repository and an archived repository each write a report with a clear
`Result:` line. Symlinks that leave the checkout, paths with `..`, broken
workflow symlinks and binary workflow files are skipped or reported, never
read outside the cloned folder.

The 24-hour rule counts a repository and all its forks as one family. The run
finds the family by following the GitHub fork parent chain to the numeric id
of the upstream repository, not by the fork name. A fork run that is allowed
says in its report that the run counted against the upstream repository. The
per-account cap stops one account from using the day on many repositories. The
10-run daily cap still applies to all accounts together. An empty repository
writes a record line with the `no-commit` marker, so it counts toward the daily
and weekly caps.

The weekly caps are rolling windows that do not reset at Minneapolis midnight.
Each window uses the record timestamps: the exact UTC time and the Minneapolis
time beside it. A record outside the window does not count. Duplicate lines
for one run count once. A broken or truncated line, a missing date or a future
UTC time is reported and refused, never skipped. A refusal names the limit,
the account or family, and the oldest run's drop-out time. A refusal writes no
report. It appends a record line with the `refused` marker and a short reason
code. The workflow commits that refusal line to `main` before the run fails.
Run `python3 scripts/free_run_summary.py` to print one line per day with
allowed runs, refusals by reason, and accounts over 3 refusals.

## Break-glass

`git push --no-verify` skips the hook entirely. Use sparingly — the CI copy of
the audit still runs server-side, and each attempt is recorded.

## Audit log

Every attempt appends one JSON line to `.git/pre-push-audit.log`:

```json
{"ts":"2026-11-14T18:22:31Z","result":"blocked","fails":["tests — make test exited 2"],"warnings":1}
```

## Files

| File | Purpose |
|------|---------|
| `hooks/pre-push-audit.sh` | The audit engine (installed as `.git/hooks/pre-push`) |
| `install.sh` | install / audit / status / uninstall |
| `.pre-push-audit.conf.example` | Configuration template |
| `CHECKLIST.md` | Human checklist mirroring the automated gates |
| `ci-audit.yml` | Root copy-and-go GitHub Actions workflow for other repositories; its action pins must match the canonical workflows (P23) |
| `scripts/check_workflows.py` | Workflow checker — rules P1–P9 |
| `scripts/hardening_rules.py` | Workflow checker — rules P11–P19, P33 and P34 |
| `scripts/collect_rules.py` | Workflow checker — rule P20: a test the runner would skip |
| `scripts/check_all.py` | Runs every rule set, including P25, P26, P27, P28, P33, P34, P35, P36, P37, P38, P39, P41, P42, P43, P44, P45, P46, P47, P48, P49, P50, P51, P52, P53, P54, P55, P56, P57, P60, P61, P62, P63, P106, P107, P108, P109, P110, P111 and P112; this is the entry point |
| `scripts/knowledge_check.py` | CI knowledge base guard — rule P27: every K entry has all eight fields, a valid status, and a checker rule or manual reason; the P list has no gaps or duplicates |
| `scripts/check_test_customers.py` | Test customer guard — rule P28: no test in `tests/` reads the live `customers/` folder or real customer data; use a temp folder or fixture and keep `EXAMPLE-` out of counts, status and strict checks |
| `reports/no-automated-guard.md` | Causes with no automated check yet, newest first; written by `scripts/knowledge_check.py --write-report` |
| `plans/knowledge/flakes.json` | Flake ledger — appended rows for same-commit red-then-green workflow groups across the 18 contract repos, with status `open` or `closed` after 20 later-commit runs without the same flake; written by `scripts/flake_ledger.py` (K-76) |
| `reports/cause-discovery-2026-12-17.md` | Cause discovery pass for the 14 days ending 2026-12-17: every failed main run, failing job/step, key log line and cause |
| `reports/red-runs-2026-12-17.md` | Red runs outside the main head for the 7 days ending 2026-12-17: every failed/timed_out branch/event run, grouped by repo, workflow, failure line and cause; billing and quota runs dropped. Now repeatable with `scripts/red_runs.py` and `.github/workflows/red-runs.yml` |
| `reports/guard-breaks-2026-12-17.md` | Guard break audit: every P rule and wired checker with the break test that makes it fail and the damage it simulates; `tests/test_guard_breaks.py` fails when a rule or wired checker has no passing break row or its test is missing |
| `scripts/check_hook_drift.py` | Hook checker — rule P10: a repo's `hooks/pre-push-audit.sh` must match the canonical copy |
| `scripts/check_checker_drift.py` | Checker copy guard — rule P21: StepOne's `scripts/check_workflows.py` must match the canonical copy |
| `scripts/check_self_check_drift.py` | Self-check template guard — rule P22: every repo's self-check template must match the canonical copy and render its committed workflow; skips an app-only `scripts/self_check.py` (K-40) |
| `scripts/repo_organizer.py` | Repository Organizer switch and dry-run report — reads `config/organizer.json` with one master switch, one switch per repository and one `host` per repository (`github` by default, or `folder` with a `path`); prints one off line for a repository that is off, and for a repository that is on prints the host it read, the labels it would add, issues with no label, issues and branches quiet for 30 days or more, missing templates, a missing or very thin README, the README how-to-run section and top-level files with no clear place; prints one plain line for a watched GitHub repository with no settings entry; `--dry-run` prints the report and writes nothing anywhere; `--save` also writes the report and summary to `reports/organizer/<YYYY-MM-DD>.md` and `.json` and replaces that day's files on a second run (P90, P91, P92) |
| `scripts/organizer_core.py` | Repository Organizer core rules — read a plain folder of files with no network calls and build the one plain report shape that every host uses (P90, P91) |
| `scripts/organizer_hosts.py` | Repository Organizer host adapters — `folder` for a path on disk and `github` for the GitHub API with GET requests only; a GitLab or Bitbucket adapter is the next host to add (P90, P91) |
| `scripts/organizer_templates.py` | Repository Organizer template preview and write — `--preview --repo <owner/name>` prints the exact issue template and pull request template files with full content and path and writes nothing; `--write --repo <owner/name>` opens one pull request with `.github/ISSUE_TEMPLATE/issue.md` and `.github/PULL_REQUEST_TEMPLATE.md` only when the top-level `allow_template_pull_requests` switch in `config/organizer.json` is `true` and the repository is on, refuses plainly when the switch is off, the repository is not listed or off, a template already exists or the branch already exists, never force-pushes or overwrites a template, and never merges: a person merges the pull request by hand (K-164) |
| `config/organizer.json` | Repository Organizer settings — master `enabled` switch, one `enabled` switch per repository, one `host` per repository (`github` by default, or `folder` with a `path`) and the top-level `allow_template_pull_requests` template write switch, all `false` by default; a missing file means off for every repository |
| `docs/REPOSITORY-ORGANIZER.md` | Repository Organizer guide in plain words: what the organizer does, the master and per-repository switches, the template write switch, how to preview the two template files, how to run the dry run and that a template pull request needs a hand merge |
| `config/shared-files.json` | Shared-files table — one entry per file shared between repositories: canonical path, copy path, exact or render comparison, and the repositories that must carry it; rule P57 reads it |
| `scripts/check_shared_drift.py` | Shared-file drift guard — rules P57 and P65: P57 compares every listed repository byte for byte, or renders `.github/workflows/self-check.yml` from the canonical template; P65 (`--clones DIR --p65`) checks every contract repository that has a file at every table path, not only listed repositories, fails with repository, path and byte difference on drift or an unlisted copy, reports only, and prints one summary line such as `ok (18 repos, 94 copies, 0 drift)`; findings name the file, repository and reason (K-73, K-84) |
| `scripts/check_gate_timeout.py` | Gate timeout and nested end-to-end guard — rule P66 (`CI-GATE-TIMEOUT-AND-NESTED-E2E`): in a repository with `scripts/check_all.py`, a full-gate job must have `timeout-minutes` of at least 20 and strictly more than the gate's own rule timeout, and an end-to-end test that runs `scripts/check_all.py` nested must pass `CHECK_ALL_SKIP_TESTS=1`; findings name the file, line, job and K-86 (`--clones` checks contract checkouts) |
| `scripts/check_preflight_guard.py` | Pre-merge preflight guard — rule P67: canonical `KingVacua/pre-push-audit` must keep `scripts/pr_preflight.py` non-empty and `.github/workflows/pr-preflight.yml` with an `on.schedule` trigger and a step that runs `scripts/pr_preflight.py --all-repos`; other repositories are skipped; findings name the file, line and K-78 |
| `scripts/check_flake_guard.py` | Flake ledger guard — rule P68: in a checkout with `contract/contract.json`, `scripts/flake_ledger.py` must exist and not be empty, `plans/knowledge/flakes.json` must be a JSON object with a `flakes` list of objects, and `.github/workflows/flake-ledger.yml` must have an `on.schedule` trigger and a job that runs `scripts/flake_ledger.py --all-repos`; other checkouts are skipped; findings name the file, line and K-76 |
| `scripts/check_rehearsal_guard.py` | Rehearsal hardening guard — rule P69: in a checkout with `contract/contract.json`, `scripts/rehearsal_safety.py` and `tests/test_rehearsal_hardening.py` must keep the shared safety helpers and hardening break tests, and the six K-70 scripts must keep `sys.dont_write_bytecode = True` before `import rehearsal_safety`, avoid host clocks, and call the required safety helpers; other checkouts are skipped; findings name the file, line and K-70 |
| `scripts/check_report_guard.py` | Report and issue hardening guard — rule P70: in a checkout with `contract/contract.json`, `scripts/report_safety.py` and `tests/test_report_scripts_hardening.py` must keep the shared safety helpers and fake-transport break tests, and the five K-69 scripts must import `report_safety` and use the shared plain argument parser, redacting text helper, bounded reader and required id, output and atomic-write helpers; other checkouts are skipped; findings name the file, line and K-69 |
| `scripts/check_site_payload_guard.py` | Site payload fixture and live drift guard — rule P71: in a checkout with `contract/contract.json`, `config/site_payload.json` must list a contract with valid hex pins and a safe fixture path, each pinned fixture must exist and match the manifest commit and blob pins in its header and body, `scripts/check_site_payload.py` must keep the live check and the infrastructure failure path for a fetch error, `tests/test_site_payload.py` must keep the stale-fixture, live failure and fetch-infrastructure break tests, and `.github/workflows/site-payload-drift.yml` must keep its push and schedule triggers and run `scripts/check_site_payload.py --live`; other checkouts are skipped; findings name the file, line and K-67 |
| `scripts/check_gdscript_gate.py` | Godot GDScript style gate guard — rule P72: in a checkout with a Godot workflow, the parsed `gdscript` job must install an exact pinned `gdtoolkit==X.Y.Z`, keep `gdparse` blocking over `game`, keep `gdlint game` and `gdformat --check game`, and every `res://...gd` script named in the workflow must exist and not be empty; other checkouts are skipped; malformed workflow YAML is left to P43; findings name the file, line and K-65 |
| `scripts/check_job_permissions.py` | Job permissions guard — rule P73: reads every workflow and the local steps and scripts each job runs, compares the scopes the job needs with the token from the top-level and job `permissions:` blocks (unlisted scope = `none`), and prints one plain line per fault when a job reads issues without `issues` read, needs a write scope it lacks, has no `permissions:` block under a top-level list, uses `write-all`, or grants more than its steps use; a workflow with no `permissions:` anywhere and no API step passes, and file, test and build steps need no extra scope; findings name the file, line, job and K-88 |
| `scripts/check_run_cancellation.py` | Run cancellation guard — rule P74: reads every workflow and reports each workflow-level or job-level `concurrency` block whose `cancel-in-progress` is true and whose `group` is keyed on a ref with no commit id; a key with `github.sha` or another commit id passes, as does `cancel-in-progress: false` or a group with no ref; findings name the file, line, job or workflow, the `group:` line and K-90 |
| `scripts/check_scheduled_concurrency.py` | Scheduled concurrency guard — rule P78: reads every workflow with a `schedule` trigger and reports each workflow-level `concurrency` group with no ref key; a ref key passes, `status-writers-main` (P29) and `.github/workflows/self-check.yml` (P64/P22) pass, a missing concurrency block is left to P13 and malformed YAML to P43; findings name the file, line, `group:` line and K-92 |
| `scripts/check_test_timing.py` | Test timing guard — rule P58: fails a raw sleep or a wall-clock time measurement in a Python test file or a GDScript test file (including `game/tests/*.gd`) unless the same line carries a reviewed `# P58 allowed: <reason>` marker; a marker without a reason fails; supports `--all-repos --contract contract/contract.json [--clones DIR] [--scan-config PATH]` with named exclusions in `config/test-timing-scan.json`; findings name the test file, line and K-75 or K-150 |
| `scripts/check_timing_failure_guard.py` | Workflow timing failure guard — rule P114: fails a workflow `run:` step that measures elapsed wall time, compares it with a threshold and exits nonzero, returns nonzero, raises or asserts, unless the comparison line carries a reviewed `# P114 allowed: <reason>` marker; a marker without a reason fails; advisory timing logs and non-timing failures pass; findings name the workflow file, line and K-151 |
| `scripts/carrier_sync_guard.py` | Carrier sync guard — rule P115: for one target repo and sync branch, proves the branch exists and changes only a shared file plus expected generated docs, detects and runs the target repo's own test command in a fresh clone under a time cap, and after merge reads the newest main runs on the new main SHA and fails on failure, timed_out or startup_failure; `--dry-run` only reads and prints each step; a missing test command fails plainly (K-162) |
| `scripts/check_time_fragility.py` | Time fragility guard — rule P59: fails a real sleep or an unbounded subprocess inside a test whose step timeout is under 1 second (or `--threshold`), and a shared step timeout while a step sleeps; supports `--json` and `--all-repos --contract contract/contract.json`; findings name the file, line, sleep or subprocess, timeout and K-77 |
| `scripts/heal_missed_schedules.py` | Shared schedule healer — default cross-repo self-check mode plus `--own-repo` mode (rule P62): `--own-repo` heals only the repository it runs in, reads the local schedule map, checks each scheduled workflow's newest completed `main` run, dispatches a workflow only when it is older than its expected cron gap, never dispatches itself, keeps a 60-minute cooldown in `status/heal.json`, supports `--dry-run`, prints a checked/dispatched/skipped line, and creates or updates one issue titled `Missed schedule healing` with marker `<!-- schedule-heal-summary -->` in place only when it heals something; details are in K-81 and K-82 |
| `scripts/check_heal_workflow.py` | Schedule-healer presence and cron guard — rule P63: a repository carrying `.github/workflows/self-check.yml` must also carry `.github/workflows/heal-schedules.yml`, and the healer cron must not share a UTC minute with any other workflow in that repository; findings name K-82 |
| `.github/workflows/heal-schedules.yml` | Shared own-repo healer workflow (rule P63): every 30 minutes at :01 and :31 UTC and by hand with `dry_run`; runs `.github/self-check/heal_missed_schedules.py --own-repo --repo "$GITHUB_REPOSITORY" --root . --state status/heal.json`, uses the built-in `GITHUB_TOKEN`, grants `actions: write`, `issues: write` and `contents: write` only on its own job, commits the cooldown state, and never dispatches another repository; the `heal-backstop` job in `.github/workflows/check-workflows.yml` dispatches this workflow on pushes to main and twice a day so a dropped 30-minute schedule is recovered (K-82, K-166) |
| `scripts/dispatch_heal_schedule.py` | Schedule drift backstop — reads every scheduled workflow in its own checkout, reads the newest `main` run for each through the built-in token, dispatches only a workflow older than twice its expected cron gap (fresh, active and never-run workflows are left alone), writes one run-summary line per dispatch with repo, workflow, last run age and expected gap, opens or updates exactly one issue titled `Schedule drift dispatch` (`<!-- schedule-drift-dispatch -->`) and never comments, reports a repository or workflow it cannot read without failing the run, and still holds the shared 403/429 retry layer for one dispatch (K-166, K-169) |
| `scripts/schedule_health.py` | Schedule health guard — rule P61: reads every workflow with an `on: schedule:` cron in the 18 contract repos through the API, reuses `schedule_map`'s cron expansion for the expected gap and last scheduled time, makes one bounded list-runs call per workflow on `main` (`per_page=5`, 10 second timeout, one short retry), treats a workflow marked `# State: gated` with a `# Gate:` line as `OK` when its newest run was `skipped` by the gate (three failed runs still fail) and, only for a never-run workflow, one bounded cached commit lookup per file for the first commit date; `STALE` means older than 2 effective gaps plus 1 hour grace (never less than 2 hours for gaps of 1 hour or under), where the effective gap is the larger of the cron gap and the median of the three gaps from the four newest runs when four runs exist, and `NEVER RAN` requires a scheduled time after the file landed on `main`; prints one plain line per scheduled workflow with repo, workflow, cron, expected gap, last run time, last success time and state (`OK`, `STALE`, `FAILING`, `NEVER RAN` or `UNKNOWN`), prints a plain line for an unparsable cron or API error, hides explained quiet jobs from `contract/schedule-health-allow.json` with a final hidden-count line that names each reason, fails an allow entry with no reason or a healthy workflow, exits 1 on visible `STALE`, `FAILING`, `NEVER RAN`, `UNKNOWN` or errors, supports `--json`, `--repo` and `--allow-list`; `scripts/check_all.py` runs P61 when a token is available and `.github/workflows/schedule-health.yml` runs the full scan with the built-in token; every comparison uses the single scan start timestamp with a one-minute future tolerance and no extra stale-boundary tolerance (K-171); details are in `docs/SCHEDULE-HEALTH.md` (K-80) |
| `contract/schedule-health-allow.json` | Allow-list for known and explained quiet scheduled workflows checked by P61; each entry names repo, workflow, state and a one-line reason, and a missing reason or a workflow that is now healthy fails P61 (K-80) |
| `scripts/schedule_map.py` | Schedule map guard — rule P60: reads every `.github/workflows/*.yml` and `*.yaml` in the 18 contract repos through the API with one bounded tarball call per repo, expands each cron line to UTC `(hour, minute)` pairs (`*`, lists, ranges and step values), prints one plain line per clash and a per-repo busiest-minute table, prints a plain line for each unparsable file or API failure, exits 1 on clashes or errors, supports `--json` and `--repo`; `scripts/check_all.py` runs P60 on every checkout; details are in `docs/SCHEDULE-MAP.md` (K-79) |
| `scripts/pr_preflight.py` | Pull request preflight — checks one open PR (`<owner/repo> <pr-number>`) or `--all-repos` across all 18 contract repos by applying its workflow and config changes to a scratch copy of fresh main and running the canonical checker the same way the workflow checker does; prints only new findings with file and line, exits 1 on findings, keeps one owner issue titled `Open pull request preflight findings` updated in place with PR link, finding and last-seen day, drops merged or closed PRs, keeps prior rows and fails plainly on an API error, and never pushes, comments on another repo or merges (K-78) |
| `scripts/repeat_tests.py` | Repeat-run helper — runs the full unittest suite in a row and stops on the first red run; the default is 20 runs so a flaky test is seen before merge (K-75) |
| `scripts/flake_ledger.py` | Flake ledger — reads the newest completed main runs for one repo or all 18 contract repos (`--all-repos`), records every same-commit failed-then-success workflow group in `plans/knowledge/flakes.json` with run ids, failure and success times, minutes lost, failing Python test and assertion line, keeps one issue titled `Flaky checks in the last 30 days` updated in place only when a test flaked twice or more in 30 days, and prints the flakes, repeats and worst test for the weekly ecosystem report (K-76) |
| `scripts/check_ci_audit_drift.py` | Root template guard — rule P23: every action pin in `ci-audit.yml` must match the canonical workflows |
| `scripts/check_action_pin_agreement.py` | Workflow pin guard — rule P24: every action in the canonical workflows uses one SHA in all of them |
| `scripts/check_workflow_state.py` | Workflow state guard — rule P25: every canonical workflow declares a backed-up purpose and state |
| `scripts/check_workflow_commands.py` | Workflow command guard — rule P36: no `run:` block expands an untrusted GitHub event field inline; use an `env:` variable and use `"$VAR"`; exceptions live in `.github/workflow-command-allowlist.txt` |
| `scripts/check_workflow_permissions.py` | Workflow permission guard — rule P37: no workflow-level write scope; set top-level `permissions: {}` or read-only scopes and grant write scopes on the job that needs them. Rule P79: every workflow declares a top-level `permissions:` block, no `permissions: write-all`, and every top-level or job-level write scope is on the script's explicit allowlist (actions, checks, contents, deployments, issues, pages, pull-requests, statuses) and used by a step; `--clones` checks contract checkouts and `--rule P79` prints P79 findings |
| `scripts/check_workflow_timeouts.py` | Workflow timeout guard — rule P83: every job that runs steps sets a plain integer `timeout-minutes` from 1 to 60; a missing value, 0, a negative, a decimal, a string, an expression or a value above 60 fails, a reusable-workflow call job (`uses:` with no steps) and a job guarded with `if: false` are skipped, and findings name the job id line and K-95 (`--clones` checks contract checkouts) |
| `scripts/check_test_requirements.py` | Test requirements install guard — rule P106: scans the workflows in `KingVacua/pre-push-audit` itself and fails when a job runs `pytest` with no earlier step in the same job that installs `requirements.txt` (for example `python -m pip install -r requirements.txt`); other repositories are skipped; an unreadable or malformed workflow fails loud; findings name the file, line, job, step and K-113 |
| `scripts/check_organizer_commit_guard.py` | Organizer commit lookup guard — rule P107: checks `scripts/organizer_hosts.py`, `.github/workflows/organizer-report.yml` and `tests/test_repo_organizer.py` in `KingVacua/pre-push-audit` itself; fails a `/commits/{branch}` endpoint, a raw unencoded branch name, a bare `$(...)` capture or a dropped error print path, and a fake-transport test missing a branch name with `/`, `#` and `+` or `unexpected URL`; other repositories are skipped; an unreadable or malformed checked file fails loud; findings name the file, line and K-102 |
| `scripts/check_launch_gate.py` | Launch gate guard — rule P108: reads a target repository's shared launch gate helper, its catalog and its scheduled workflows by path; fails a missing value not named in the one `SKIP` line or step summary, network work before the gate, a skip while every value is set, an unguarded dependent step, a gated workflow with no skip step, a malformed catalog or an unreadable or malformed checked file; skips a repository with no shared launch gate; findings name the file, line and K-87 |
| `scripts/check_redirected_log_guard.py` | Redirected log guard — rule P109: reads every workflow in a checkout and fails a step that redirects output to a log and captures `$?` or prints the log unless it puts `set +e` before the redirected command, captures its exit code with `code=$?`, prints the captured log before exiting, and checks or returns that exit code; a plain log writer with no capture or print is skipped; unreadable, malformed or structurally broken workflow files fail loud; findings name the file, line and K-64 |
| `scripts/check_bundle_guard.py` | Git bundle guard — rule P110: reads every workflow in a checkout and fails a job that fetches, pulls or clones a `.bundle` file unless the bundle is built in the same job before the fetch, `git bundle verify` runs before the fetch, a part-file glob has an empty-glob guard, a decoded bundle passes `[ -s <bundle> ]`, and the branch keeps every matched part file with at least one match and no empty part; a job or workflow with no bundle fetch is skipped; unreadable, malformed or structurally broken workflow files fail loud; findings name the file, line and K-63 |
| `scripts/check_scheduled_retry_guard.py` | Scheduled retry guard — rule P111: reads `KingVacua/VacuaInterval`'s `book-vacua-adaptive.yml` and `projects/BOOK-VACUA/adaptive/automation.py` by path and fails a workflow with no `schedule` trigger, a test failure hidden by a trailing OR-true suffix, `continue-on-error: true` or a retry loop, an HTTP retry that catches 4xx, a broad `except Exception` or bare `except` retry, missing adaptive files on the canonical repository, and unreadable, malformed or structurally broken files; other repositories are skipped; findings name the file, line and K-62 |
| `scripts/check_bridge_ready_guard.py` | Bridge readiness guard — rule P112: reads `KingVacua/VacuaInterval`'s `book-vacua-bridge-tests.yml`, `projects/BOOK-VACUA/bridge/smoke.py` and `projects/BOOK-VACUA/bridge/server.py` by path and fails a smoke step with no earlier `bridge_core.py` step, a smoke script with no bridge start or bounded wait, a probe before `/readyz`, a readiness check missing HTTP 200 or JSON status `ready`, a missing readiness failure, a server with no `/readyz` or that reports ready with the wrong status code, missing bridge files on the canonical repository, and unreadable, malformed or structurally broken files; other repositories are skipped; findings name the file, line and K-61 |
| `scripts/alert_guard.py` | Security alert guard — rule P84: reads the open code scanning and Dependabot alert lists for this repository with GET requests only, prints both counts and the alert numbers, exits 1 when either count is above 0 and exits 2 when the check itself cannot run; `--dry-run --code-count N --dependabot-count M` proves the comparison with fake counts and makes no network call, and `.github/workflows/alert-guard.yml` runs it weekly on Monday in the 09:00 UTC hour with one minute per repository (pre-push-audit at 09:29 UTC) and by hand (K-99, P87). |
| `scripts/stale_recycler.py` | Stale recycler — rule P98: once a week (Monday 05:00 UTC, schedule and `workflow_dispatch`) reads the 18 repositories in `config/recycle.json`, with the five frozen guard-flagged repositories read-only, and finds remote branches merged or older than 30 days with no open PR, open PRs with no activity for 14 days, docs whose links or script/command paths no longer exist, files in an old format (legacy name or older JSON `schema_version`) and closed knowledge entries with no automated prevention rule; each item becomes a salvage note in `docs/salvage/<date>.md`, a triage line for the failure-triage class list, a knowledge entry draft for `plans/knowledge/ci-causes.md`, or a one-line safe-to-delete mention for Jermont to approve, and nothing is ever deleted; it opens at most one PR per writable repo or one combined pre-push-audit PR plus plain comments on old PRs where the token allows, never changes a frozen repo beyond reading and commenting, never stops after a failed route, and records real counts instead of repeating an older baseline; `--local-root` with `--open-prs-json` supports an offline real-state run (`tests/test_stale_recycler.py`; K-107). |
| `scripts/failure_triage.py` | Failure triage — rule P97: classifies a failed run or PR into one fixed class (`flake-timing`, `missing-tool`, `missing-secret`, `permission`, `timeout`, `dependency-drift`, `oversized-file`, `data-or-db`, `real-code`, `unknown`), prints one evidence line matched to a K entry in `plans/knowledge/ci-causes.md` and a plan, and with `--heal` heals only `flake-timing` (one rerun of the failed jobs), `timeout` (a PR that raises that one job's `timeout-minutes`) and `missing-tool` (a PR that adds the recorded install step); every other class and all five frozen guard-flagged repos get a fix brief only, and a missing secret names the exact secret for the owner without its value. `--preflight` classifies failed runs on a PR's last commit and comments the verdict and plan once with marker `<!-- failure-triage-preflight -->`, never a required check; `--runtime` checks `https://vacuainterval.com` root, `/pricing` (`$9.77`) and `/fix-log` and classifies a broken response (`tests/test_failure_triage.py`, `docs/failure-triage.md`; K-106). |
| `scripts/process_guard.py` | Process guard — rule P88: reads every repository in `config/organizer.json` (all 18, including a switched-off repository) through the GitHub API with GET requests only and prints one line per repository; every workflow file in `.github/workflows/` has a `concurrency:` group except a deploy or release workflow, every job has `timeout-minutes` except a reusable-workflow call job, the root `AGENTS.md` exists with a branch line, a pull request line, an all-jobs-pass line and a never-weaken line, and no workflow pushes to a protected branch except the known customer-report writers in `KingVacua/pre-push-audit`; a push with a branch variable in the refspec is dynamic and skipped, and a bare `git push` targets the default branch; every workflow with a `schedule:` trigger also declares `workflow_dispatch` so the self-check can dispatch it (K-110); every non-frozen repository's root `requirements.txt` holds only exact `==` pins (P99, skipping the five frozen read-only repositories); exits 1 on any finding and 2 when the check itself cannot run, and prints `ok (18 repos)` when clean (`--organizer config/organizer.json`; the workflow job passes the built-in `github.token` as `GITHUB_TOKEN` because this repository has no `GH_TOKEN` secret) (K-105). |
| `scripts/check_workflow_arguments.py` | Workflow argument guard — rule P38: workflow commands that call repo scripts must pass arguments the script's `argparse` parser accepts; findings name the file, line and command (`--clones` checks contract checkouts) |
| `scripts/check_workflow_secrets.py` | Workflow secret guard — rule P39: a step that only runs scripts using public data or an optional token must not have a required guard on a missing secret, and workflow docs must not mark an optional token required; findings name the file, line and reason (`--clones` checks contract checkouts) |
| `scripts/check_gate_tools.py` | Gate tool guard — rule P41: a step that runs pytest, ruff, a script that imports pytest or the audit gate must have an earlier install when the runner image does not ship the tool, and a script must not fall back to another runner on an import error; findings name the file, line, tool and reason (`--clones` checks contract checkouts) |
| `scripts/check_caps_drift.py` | Free run cap drift guard — rule P117: reads `config/free-owner-run.json` and fails a stale cap number in current docs, source comments, source defaults or cap assertions in `tests/test_free_owner_run.py`; skips examples, placeholders and historical lines; fails with a plain line naming the config file when it is missing; `tests/test_caps_drift.py` proves each case; wired into `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` (K-196) |
| `scripts/check_generated_drift.py` | Generated data drift guard — rule P119: reads the knowledge note (`plans/knowledge/ci-causes.md`, or `app/data/ci-causes.md` where that is the note), parses every rule id from K-1 to the newest, and compares it with `app/data/ci_fixes.json`, `app/data/ci_fixes_state.json` and `docs/RUNBOOK.md` when present. Fails a rule in the note with no data entry, a data entry with no rule, a duplicate id, a numbering gap (reserved K numbers are not gaps) and a mismatched rule title, each finding naming the id; prints the source, rule range, compared pairs and pairs it cannot check automatically because they come from live GitHub data. `tests/test_generated_drift.py` proves the clean fixture and every drift fixture; wired into `scripts/check_all.py` and `.github/workflows/pre-push-audit.yml` (K-199) |
| `scripts/check_date_rollover_guard.py` | Date rollover guard — rule P120: reads every Python test file and every production Python module that calls the clock and formats a date, and fails when a test that references that production code asserts a literal 4-digit year or ISO date without pinning the clock, passing a fixed date or carrying a reviewed `# P120 allowed: <reason>` marker; a marker with no reason fails too; `--clock-rollover` runs the affected keepalive test with the clock frozen at `2027-12-31 23:59 UTC` and `2028-01-01 00:01 UTC` and prints one pass line for each; `tests/test_date_rollover_guard.py` proves the violating, derived and pinned fixtures, the reverted keepalive case and wiring; wired into `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` (K-200) |
| `scripts/check_money_filter_guard.py` | Money filter guard — rule P121: reads every production Python file and checks each script that reads customer folders or writes a money, report, ledger, cancel, mail, status or onboarding result; fails when the script defines its own skip or filter helpers, hardcodes an `EXAMPLE-`, demo or KingVacua own-repo filter, or does not call `owner_dues.is_skipped_folder`, `skipped_folders`, `list_customers` or `list_customers_for_month`; keeps an exact allow list with a one-line reason beside each entry for the helper itself, tests, index-only onboarding, rehearsal harnesses and sandbox; `tests/test_money_filter_guard.py` proves a copied filter fails, a helper caller passes, the helper and allow-listed files are not flagged, the CLI line and summary, and a break test that injects a copied filter into `money_summary.py`; wired into `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` (K-204) |
| `scripts/check_owner_dues_issue_guard.py` | Owner dues issue guard — rule P122: reads `scripts/owner_dues.py` when present and fails when `find_existing_issue` filters issues by state or stops calling `body_has_marker`, when `list_issues` does not request `"state": "all"`, or when the `owner-dues:%s` marker constant is missing or changed; each finding names the file, line and K-205; a repository without `owner_dues.py` is skipped (`tests/test_owner_dues_issue_guard.py` proves the closed-skip and open-only fixtures fail, the clean fixture and absent file pass, CLI output and a break test on the real `owner_dues.py`; `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` run it; K-205). |
| `scripts/check_owner_dues_billing_guard.py` | Owner dues billing guard — rule P123: reads `scripts/owner_dues.py`, `scripts/add_customer_from_request.py` and `customers/index.json` when present and fails when `OWN_OWNER` is not KingVacua, `_is_skipped` stops skipping EXAMPLE- folders, `"demo": true` entries or KingVacua own repos, `skipped_folders` or `list_customers` stops using that skip list, `render_body` or `open_monthly_issue` stops printing `Skipped entries: %d (demo or own-repo, not billed).`, `refresh_index` drops the demo marker, or a KingVacua entry in `customers/index.json` is not marked `"demo": true`; each finding names the file, line and K-206; a repository without those files is skipped (`tests/test_owner_dues_billing_guard.py` proves the demo, own-repo, skipped-count, marker and index fixtures fail, the clean fixture and absent files pass, CLI output and break tests on the real `owner_dues.py`, `add_customer_from_request.py` and `customers/index.json`; `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` run it; K-206). |
| `scripts/check_customer_yaml_guard.py` | Customer YAML guard — rule P124: reads `scripts/workflow_text.py`, `scripts/check_workflow_state.py` and `scripts/customer_scan.py` when present and fails when the strict YAML reader loses flow-map, multi-line flow-list, scalar-continuation, anchored block scalar or empty-key scalar support, stops raising `WorkflowParseError` on invalid quoted or flow YAML, `load_yaml` stops passing `strict=True` in the state checker, `customer_scan._state_findings` stops calling `check_workflow_state.check_findings`, or `_state_finding` loses the Medium `Workflow state needs attention` fallback; findings name the file, line and K-207; a repository without those files is skipped (`tests/test_customer_yaml_guard.py` proves the failing fixtures, absent files, CLI output and break tests on the real `workflow_text.py`, `check_workflow_state.py` and `customer_scan.py`; `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` run it; K-207). |
| `scripts/check_payment_link_guard.py` | Payment link guard — rule P125: reads the checkout when `scripts/customers_watch.py` exists, requires one top-level `PAYMENT_LINKS` string constant with the exact PayPal and Cash App links, and fails when either link is written by hand, the dead old PayPal address appears anywhere, or the PayPal handle appears in template or report text outside that constant; findings name the file, line and K-213; tests and generated customer report files under `customers/*/reports/` may show the live links they assert or deliver, while the dead address check still runs on them; a repository without `scripts/customers_watch.py` is skipped (`tests/test_payment_link_guard.py` proves the clean fixture, hand-written PayPal and Cash App links, dead address, handle text, missing or changed constant, unreadable-file loud fail, CLI output and a break test on the real `owner_dues.py`; `scripts/check_all.py` and `.github/workflows/pre-push-audit.yml` run it; K-213). |
| `scripts/check_workflow_liveness.py` | Dead workflow guard — rule P118: read-only, no network; reads every workflow file in `.github/workflows/` and fails a YAML parse error, missing/unknown `on:` trigger, bad `schedule` child or cron that is not a five-field string, impossible/out-of-range cron or past once-style schedule, missing local reusable workflow or local action directory without an action metadata file, undeclared or unsupplied required reusable workflow input, undefined step/job output or `needs:` job, and a present but empty `permissions:` block on a job that pushes, comments or dispatches. A runner label used nowhere else that looks like a typo of a real GitHub label is a separate `WARNING:` line and never fails. Does not check `run:` script semantics, external actions/workflows, every trigger filter, dynamic output names or secrets; `tests/test_workflow_liveness.py` proves the good fixture, the unusual legal cron fixture, one failing fixture per fault and the warning-only case; wired into `scripts/check_all.py` and `.github/workflows/pre-push-audit.yml` (`.github/workflows/check-workflows.yml` runs it through `check_all.py` without adding a 41st step to its already over-15 `check` job) (K-197) |
| `scripts/check_doc_commands.py` | Doc command guard — rule P42: `README.md`, `docs/OPERATIONS.md` and `docs/SERVICE-RUNBOOK.md` name only scripts, flags, paths, workflows and repositories that exist; placeholder examples check only script names and flags; findings name the doc file, line, missing item and reason (`--clones` checks contract checkouts) |
| `scripts/check_site_payload.py` | Site payload guard — reads every payload contract in `config/site_payload.json`, checks that each pinned fixture header and body match its recorded site commit and git blob SHA, and compares the fixture payload keys with the intake field constants named in the manifest; prints one plain match line per contract or one plain line per missing or extra key and exits nonzero on a mismatch. `--contract <name>` checks one contract, `--site-file` checks a site checkout, `--manifest` reads another manifest, and `--live` fetches each public site file at its `site_ref` branch and fails when the fixture is stale or the live payload mismatches; a fetch error prints `Site payload infrastructure failure: ...` with exit code 2 and never a drift line (K-112) |
| `scripts/site_payload_drift_issue.py` | Site payload drift issue tracker — reads `config/site_payload.json` and the plain output from `scripts/check_site_payload.py --live`; on failure opens or updates one open issue assigned to KingVacua titled `Site payload drift found (YYYY-MM-DD)` with marker `site-payload-drift`, naming each changed key, the site file and commit, the fixture pin and the runbook refresh commands; comments only when facts change, opens a new issue after a closed one, and on a passing check comments on and closes the open marker issue; a failed check with no tracked issue exits nonzero; an exit code other than 0 or 1 is reported as an infrastructure failure and opens, updates or closes no issue (K-112) |
| `config/site_payload.json` | Cross-repo payload contract list — one entry per site payload: name, site repo, site path, branch, event type, pinned site commit, source git blob SHA, fixture path, intake script and intake field constant names; add one entry to cover a new payload without a new script |
| `scripts/record_payment.py` | Payment ledger writer — run by hand with `--customer`, `--month`, `--amount`, `--date`, `--note`, optional `--replace` and `--dry-run`; refuses unknown or `EXAMPLE-` customers, bad month or date, wrong amount, duplicates without `--replace`, and missing fields; writes `customers/<owner>-<repo>/payments/<YYYY-MM>.json` with no card or bank data, no mail, no issue and no charge |
| `scripts/payment_ledger.py` | Shared payment ledger reader, shape checker and arrears helper used by `record_payment`, `owner_dues`, `money_summary` and `check_money_cycle`; one place answers earlier unpaid months and total owed for a customer and reference month using `MONTHLY_PRICE` |
| `scripts/cancel_customer.py` | Customer cancellation writer — run by hand with `--customer`, `--month`, `--date`, `--note`, optional `--dry-run` and `--undo`; refuses unknown or `EXAMPLE-` customers, bad month or date, missing fields, a stop month before the first recorded month, and an existing cancellation unless `--undo` is given; writes `customers/<owner>-<repo>/cancel.json` with no deletion, mail, issue, other repo or card data |
| `scripts/customer_cancel.py` | Shared cancellation reader, shape checker and active-customer helper used by `cancel_customer`, `owner_dues`, `payment_ledger`, `money_summary`, `check_money_cycle` and `customers_watch`; checks the cancel file belongs to a real customer, has the right shape, valid month and date, and a stop month not before the first recorded month |
| `scripts/cancel_rehearsal.py` | Temporary-folder cancellation scenarios shared by `month_rehearsal` and `customer_rehearsal`: cancelled after paying, cancelled while owing an earlier month, cancelled before the current dues run, a bad cancel file and an undo |
| `scripts/customer_status.py` | Customer money status view — run by hand to print one plain block per real customer folder with repository, folder, first month seen, last report committed, last month paid and amount, month now due and amount, and a standing line (`paid up`, `due this month`, `behind since <month>`, `cancelled from <month>` or `not started`), then totals that match `money_summary`; `--json` gives the same facts in a stable shape, `--customer <folder>` shows one customer, `--reports` keeps the older overdue-report view; read-only and exits nonzero with a plain line naming the file on a broken ledger, cancel file or unreadable folder |
| `scripts/money_summary.py` | Monthly money summary issue with per-customer paid or unpaid lines, total collected and total still due, plus earlier unpaid months and total owed per customer and by everyone; an unpaid current customer and an earlier unpaid debt line are not gaps |
| `scripts/check_money_cycle.py` | Money watchdog issue for missing reports, mail bodies, dues issues and payment ledger findings, including paid-month dues and summary facts; checks every month named in an arrears line has a customer report and no ledger record and that arrears totals equal the count times the monthly price |
| `scripts/new_customer_issue.py` | New-customer issue for Jermont: opens one issue assigned to KingVacua titled `New customer: <owner>/<repo>` with marker `new-customer:<folder>` when a new real customer folder is created; comments once when facts change, opens a new issue after a closed one, skips `EXAMPLE-`, uses an existing money or customer label only, and sends no mail or payment |
| `scripts/check_workflow_yaml.py` | Workflow YAML guard — rule P43: a workflow must have a valid top level, an `on:` trigger and a non-empty `jobs:` mapping; a stray line at column 1 or a missing required property names the file, line and K-28 (`--clones` checks contract checkouts) |
| `scripts/check_workflow_shell.py` | Workflow shell guard — rule P44: a step that runs under `sh` (a container job with no shell override, or an explicit `shell: sh`) must not use the bash-only `pipefail` option; findings name the file, line, job, step and K-29 (`--clones` checks contract checkouts) |
| `scripts/check_workflow_git.py` | Workflow git guard — rule P45: a push step with `persist-credentials: false` in this repo or a `self-check.yml` writes the local auth header before the push and unsets it after; every `git commit` has `git add` earlier in its step; every commit, rebase or pull with `--rebase` has all four git identity env keys or local `git config user.name` and `user.email`; findings name the file, line, job, step and K-35, K-36 or K-37 (`--clones` checks contract checkouts) |
| `scripts/check_self_check_guard.py` | Self-check guard — rule P46: every `self_check.py` copy picks the dispatch target from the workflow `file` field, not the display `name`, and this repo keeps the display-name regression test; every local `.github/self-check/*.py` script used by `self-check.yml` exists, and a workflow that stages `status` creates its folder (or the script does); findings name the file, line and K-34 or K-38 (`--clones` checks contract checkouts) |
| `scripts/check_vacuainterval_registry.py` | VacuaInterval registry guard — rule P47: every VacuaInterval workflow file has one card in `ecosystem/registry.json` and every card names a real workflow; card fields and tier are valid; `may_call` and `called_by` match direct local reusable calls; a workflow with a write scope or `git push` records non-empty `writes`; reviewed `WRITERS` in `ops/hosted-gate/checks/faults.py` equals the workflows with `contents: write` or `git push`; findings name the file, line and K-32 (`--clones` checks contract checkouts) |
| `scripts/check_roles_bot.py` | Dependabot role actor guard — rule P49: repositories with a role check and Dependabot config must list `dependabot[bot]` with a role that grants `*`; findings name the file and K-39 (`--clones` checks contract checkouts) |
| `scripts/check_playwright_runner.py` | Playwright runner guard — rule P50: a job that installs Playwright browsers must not use `ubuntu-latest` or another unpinned runner unless the workflow or repo pins Playwright 1.61.0 or later, which supports Ubuntu 26.04; jobs that do not install Playwright browsers and jobs pinned to `ubuntu-24.04` pass; findings name the file, line, job, runner and K-46 (`--clones` checks contract checkouts) |
| `scripts/check_dependabot_manifest.py` | Dependabot manifest guard — rule P51: a repository whose `.github/dependabot.yml` (or `.yaml`) enables the `github-actions` ecosystem must have at least one `.github/workflows/*.yml` or `*.yaml` file or a root `action.yml` or `action.yaml`; repositories with no Dependabot config or without `github-actions` pass; findings name the repo, file, line and K-60 (`--clones` checks contract checkouts) |
| `scripts/check_unittest_discover.py` | unittest discover guard — rule P52: a workflow step that runs `python -m unittest discover` or `python3 -m unittest discover` must use a test directory with `__init__.py` or one whose tests are importable by that discover command; nested test folders need `__init__.py`; repositories without unittest discover, pytest-only steps and directories with no test files pass; findings name the repo, workflow file, line and missing `__init__.py` (`--clones` checks contract checkouts) |
| `scripts/check_workflow_paths.py` | Workflow path guard — rule P53: a workflow `run:` command must not name a missing repository script or test file; tokens starting with `scripts/`, `tests/`, `tools/`, `projects/`, `game/`, `app/` or `hooks/`, or ending in `.py`, `.sh` or `.gd` must exist; URLs, globs, variables, pattern values, quoted heredoc bodies, generated temp files and generated paths pass; findings name the repo, workflow file, line, command and missing path (K-55) (`--clones` checks contract checkouts) |
| `scripts/check_workflow_shape.py` | Workflow shape guard — rules P54 and P55: a checker or test workflow must not have `push`/`pull_request` `paths:` filters limited to `.github/` while code exists outside `.github/`, and one job must not run the same script with the same arguments, the same test command or the same step command twice; findings name the repo, workflow file, line, job and K-71 (`--clones` checks contract checkouts) |
| `scripts/check_workflow_names.py` | Workflow name guard — rule P56: a workflow file whose name starts with `apply-`, `__apply-`, `import-` or `__red_runs_import` must not sit on the default branch unless `.github/workflow-name-allowlist.txt` lists it with a one-line reason; stale, duplicate, unreasoned or unneeded allowlist entries fail; findings name the file or allowlist line and K-72 (`--clones` checks contract checkouts) |
| `scripts/check_privileged_writers.py` | VacuaInterval privileged-writer guard — rule P48: a workflow that writes the `environment-secret`, a `branch`, or `main` through the GitHub API must run its privileged write job only on `workflow_dispatch`, have an `owner-only` registry tier, and carry a plain review note naming what it writes and which token or secret it uses; narrower declared permissions appear in the finding as evidence; findings name the file, line, workflow and K-32 (`--clones` checks contract checkouts) |
| `scripts/quota_failure.py` | Shared K-30 quota classifier: marks a failed job log as a GitHub API rate-limit failure only when its failure line matches 403 or 429 with a rate limit, a secondary rate limit, or `API rate limit exceeded`; test and build failures that mention the API stay real. Used by the failed-run readers |
| `scripts/red_runs.py` | Repeatable red-runs audit: reads `uptime/repos.txt`, gets the newest run on `main` per repo, drops current main-head runs, billing failures (K-27) and quota failures (K-30), groups the rest by repo, workflow file, event and key line, names known causes and P guards, marks approval-expired runs separately, reads `/jobs` only for failed/timed_out/cancelled runs once per run, stops at the request cap and quota floor in `config/red-runs-budget.json` with a partial report and plain skipped-for-quota count, and can comment on tracked causes or open one `Red runs audit: <YYYY-MM-DD>` issue for new unknown groups; `--fixture` reads saved run JSON (`tests/fixtures/red_runs/`), and `--write` and `--json` write atomically |
| `scripts/find_live_breaks.py` | Live-break guard — rule P40: reads `uptime/repos.txt`, compares failed runs on `main` with the current head of `main`, skips API rate-limit (quota) failures with one plain line, opens one issue per repo for a live break, and comments on and closes it when main is green again; `is_live_break(run, head_sha)` is the shared check function |
| `scripts/check_schedule_freshness.py` | Schedule freshness guard — rule P26: every scheduled workflow has a recent completed run on `main`; nightly only |
| `scripts/make_runbook.py` | Generates `docs/RUNBOOK.md` from `plans/knowledge/ci-causes.md` |
| `scripts/runbook_check.py` | Runbook drift guard: every K entry covered, no stale entries, no blank lines |
| `docs/RUNBOOK.md` | Generated one-page response guide; do not edit by hand |
| `docs/audits/secrets-and-permissions.md` | Secrets and permissions audit across all 18 repos on 2026-12-21: history secret-shape matches, workflow permissions, read-only settings and tracked files |
| `docs/audits/shared-drift-check.md` | Shared-file drift check P65: every contract repository at every path in `config/shared-files.json`, including unlisted copies, the weekly schedule, command, failure line and fresh-clone summary |
| `scripts/contract.py` | Repo contract: what each repo needs, when to write it, who writes it |
| `contract/contract.json` | The one list of needs per repo, and the templates for each file |
| `contract/templates/` | The exact text of each file a tool may write |
| `achievements/catalog.json` | The achievement catalog: XP, levels and the fact each achievement checks |
| `scripts/achievements.py` | Achievement calculator: gives each repo a level and one next step |
| `status/contract-state.json` | The shared state: every open need and a short message per reader |
| `scripts/uptime.py` | Reads every repo's own status file and writes one report; no token |
| `scripts/self_check.py` | One repo heals itself with its own token; also renders that workflow |
| `.github/workflows/stale-recycler.yml` | Weekly stale recycler every Monday at 05:00 UTC (schedule and manual dispatch) in this repository; runs `scripts/stale_recycler.py --config config/recycle.json --open-pr --comment` (P98, K-107) with the built-in `github.token` and top-level `permissions: {}`; job scopes are `contents: write`, `pull-requests: write` and `issues: write`; opens at most one PR per writable repo or one combined pre-push-audit PR with `docs/salvage/<date>.md`, reads the five frozen guard-flagged repos without editing them, and never deletes a branch, PR, file or issue. |
| `.github/workflows/check-workflows.yml` | Twice-daily run (03:23 and 15:23 UTC) of rules P1–P20, P37, P38, P39, P41, P42, P43, P44, P45, P46, P47, P48, P49, P50, P51, P52, P53, P54, P55, P56, P60, P61, P62 and P63 (`check_all.py`) on every KingVacua repo, plus P10, P21, P22, P23, P24, P25, P27, P28, P33, P34, P35, P36, P57; P26 runs on the schedule only; copy drift prints one plain `Copy drift:` line per drifted repository; a second job `process-guard` runs on the twice-daily schedule, manually and on pull requests to this repository only (watch-only, not required yet; rule P88, K-105): `scripts/process_guard.py --organizer config/organizer.json` checks all 18 organizer repositories through the API with the built-in `github.token`, prints one line per repository and `ok (18 repos)` when clean, and exits nonzero on any finding; on pull requests `pr-failure-preflight` (P97, K-106) runs `scripts/failure_triage.py --preflight --comment` on the PR's last commit and comments the verdict and plan once (never a required check; skipped on push); on the schedule only `runtime-check` runs `scripts/failure_triage.py --runtime` against https://vacuainterval.com root, `/pricing` (`$9.77`) and `/fix-log` and classifies a broken response; the long `check` job skips on pull requests |
| `.github/workflows/schedule-health.yml` | Daily at 16:41 UTC (10:41 America/Chicago) and by hand; runs `scripts/schedule_health.py --contract contract/contract.json` with the built-in `GITHUB_TOKEN` (no new secret), read-only across the 18 contract repos, prints one plain line per scheduled workflow and exits nonzero on `STALE`, `FAILING`, `NEVER RAN`, `UNKNOWN`, parse errors or API errors; never pushes, comments on another repo or merges (K-80) |
| `.github/workflows/site-payload-drift.yml` | Daily live site payload check — runs every day at 14:27 UTC (08:27 America/Chicago), on each push to `main`, and by hand; runs `scripts/check_site_payload.py --live`, compares the public `KingVacua/vacua-site` `app/intake.py` at `main` with the pinned fixture and customer intake, fails the run on a stale fixture or payload mismatch, and tracks one issue assigned to KingVacua titled `Site payload drift found (YYYY-MM-DD)` with marker `site-payload-drift`; comments only when facts change, comments on and closes the open issue when the check passes, reports a fetch error as an infrastructure failure and opens no drift issue, writes no file, uses this repository's own `GITHUB_TOKEN` only in the issue job, and stays separate from the blocking workflow checker |
| `.github/workflows/weekly-audit.yml` | Monday run of the checker, the contract and the achievement calculator on all 18 repos; writes `reports/weekly-audit.md` and `reports/achievements.md` in the run and keeps one issue |
| `.github/workflows/heartbeat.yml` | Uptime report every 15 minutes; no token, no secret |
| `.github/workflows/live-breaks.yml` | Live-break sweep every 30 minutes and by hand with `dry_run` (`--dry-run`); opens and closes live-break issues with this repo's own token |
| `.github/workflows/alert-guard.yml` | Weekly read-only security alert guard every Monday in the 09:00 UTC hour, with one minute per repository (pre-push-audit at 09:29 UTC), and by hand; lists the open code scanning alerts and open Dependabot alerts for this repository with `GH_TOKEN` from `github.token`, prints both counts and the alert numbers, fails red when either count is above 0, exits 2 when the check itself cannot run, and changes no alert, comment, setting or file; uses only `contents: read`, `security-events: read` and `vulnerability-alerts: read` (`scripts/alert_guard.py`, K-99). |
| `.github/workflows/red-runs.yml` | Weekly red-runs audit every Sunday at 08:51 UTC and by hand with `days`; reads public runs, drops current main-head, billing and quota runs, groups the rest, comments on tracked causes and opens one audit issue for a new unknown group (marker `red-runs-audit:<date>`, assigned to KingVacua), prints `No findings.` when clean, and uploads `reports/red-runs.md` and `reports/red-runs.json` as an artifact |
| `.github/workflows/flake-ledger.yml` | Weekly flake ledger every Tuesday at 10:05 UTC (04:05 America/Chicago) and by hand; reads the newest main runs and failing job logs on the 18 contract repos, appends same-commit red-then-green flakes to `plans/knowledge/flakes.json`, updates one issue titled `Flaky checks in the last 30 days` in place only when a test flaked twice or more in 30 days, opens a dated pull request with the ledger, merges it only when every check passed (never pushes to main), and leaves the nightly checker unchanged (K-76) |
| `.github/workflows/pr-preflight.yml` | Every 6 hours at 01:56, 07:56, 13:56 and 19:56 UTC and by hand; scans every open PR in the 18 contract repos before merge, runs `scripts/pr_preflight.py --all-repos --contract contract/contract.json --issue-repo KingVacua/pre-push-audit`, and keeps one owner issue titled `Open pull request preflight findings` updated in place with each finding, PR link and last-seen day; drops merged or closed PRs, says so plainly on an API failure, never pushes, comments on another repo or merges, and grants `issues: write` only on its own issue job (K-78) |
| `.github/workflows/pre-push-audit.yml` | Live workflow — runs the audit on every push to this repo, and runs the shared-file drift check P65 every Wednesday at 10:33 UTC and by hand |
| `.github/workflows/customer-intake.yml` | Event-driven customer onboarding — runs on `repository_dispatch` with type `service-request` (or manual `workflow_dispatch` with the same fields), writes the request to a file for `scripts/add_customer_from_request.py --request`, runs `scripts/first_report.py`, prints the first report in the run summary, commits the customer folder, first report, index and state to `main`, and opens one issue for Jermont when a new real customer folder is created; a repeat request for the same repository is a plain no-op; it sends no mail, takes no payment and opens no PR. Firing the dispatch needs a token the site holds; that part is not done yet. |

Each repository with a `schedule:` workflow heals itself: its own
`.github/workflows/self-check.yml` runs with its own `GITHUB_TOKEN`, re-runs or
re-enables its own workflows, and writes its own `status/health.json`. The
heartbeat here only reads those files from the public raw URL. If a repository
is made private, its status file cannot be read without a token: add `GH_TOKEN`
to the heartbeat then, and the report names that repository until you do.

`.github/workflows/customer-intake.yml` is event-driven, not scheduled: it has no `schedule:` trigger, so it is not one of the 27 scheduled workflows below. Firing its `repository_dispatch` needs a token the site holds; that part is not done yet.

Scheduled workflows depend on GitHub's best-effort scheduler. Today 38
scheduled workflow files do (the full table is in `docs/OPERATIONS.md`):
Orca (`heartbeat.yml`, `self-check.yml`); Stocks-Financial (`self-check.yml`);
VacuaInterval's nine scheduled workflows (`apollyon-observer`,
`apollyon-world-work`, `book-vacua-acceptance-evidence`,
`book-vacua-adaptive`, `book-vacua-visual-assets`, `ci-response-events`,
`database-hygiene-audit`, `read-write-governance-observer`, `self-check`);
VacuaInterval-Canon (`self-check.yml`); automations (`complexity.yml`,
`scheduled-job.yml`, `self-check.yml`); this repo (`check-workflows.yml`,
`flake-ledger.yml`, `heal-schedules.yml`, `heartbeat.yml`, `live-breaks.yml`, `pre-push-audit.yml`, `pr-preflight.yml`, `red-runs.yml`, `stale-recycler.yml`, `schedule-health.yml`, `self-check.yml`, `site-payload-drift.yml`, `weekly-audit.yml`); and vacua-bridge
(`self-check.yml`). Every one, including `stale-recycler.yml` (Monday 05:00 UTC), has a `workflow_dispatch` trigger, so it can be
dispatched by hand or by the self-check as a fallback. Each of the seven repos also has a
`self-check.yml` that re-enables and re-runs quiet workflows and heals its own
missed schedules, but that self-check also depends on the scheduler; only Orca
documents an outside timer fallback in `Orca/docs/SELF-CHECK-TIMER.md`. P26
reads each schedule's newest completed run on `main` during the nightly
workflow checker, with one API call per workflow, using the existing `GH_TOKEN`
environment (or a plain skip line when it is absent). When a workflow is stale,
dispatch it by hand first, then look for the cause in its cron line or its
permissions.

## Schedule drift dispatch backstops

Four carrier repositories keep the backstop workflow from the canonical
`templates/heal-backstop.yml`: `VacuaInterval-Canon`, `vacua-site`, `Orca`
and `vacua-bridge`. Each backstop runs a short cron phase that does not
clash with another scheduled workflow in its repository, on pushes to `main`
and by hand. It checks every scheduled workflow in that repository, including
`heal-schedules.yml` and the collector workflows, and dispatches only a
workflow whose newest completed `main` run is older than twice its expected
cron gap. A repository or workflow it cannot read is reported and the run stays
green.

Each successful dispatch adds one line to the run summary with the repository,
workflow, last run age and expected gap. When any dispatch happens, the
backstop opens or updates exactly one issue titled `Schedule drift dispatch`;
it never opens a second issue and never writes a comment. The cron phase target
is at most half the shortest watched gap: 15-minute gaps target 7.5 minutes; the
closest clash-free cron phases used are 5 minutes for `VacuaInterval-Canon`
and `vacua-bridge`, and 6 minutes for `vacua-site` and `Orca`; the minutes are
written as explicit lists to satisfy P34 (details in K-169).

## Checker rules

P1–P9 are in `scripts/check_workflows.py` and tested in `tests/test_check_workflows.py`.
P11–P19, P33 and P34 are in `scripts/hardening_rules.py`.
P20 is in `scripts/collect_rules.py` and tested in `tests/test_collect_rules.py`; it reads
Python test files, not workflow YAML, so it sits in a file of its own.
`scripts/check_all.py` runs all rule sets, including P25, P26, P27, P28, P33, P34, P35, P36, P37, P38, P39, P41, P42, P43, P44, P45, P46, P47, P48, P49, P50, P51, P52, P53, P54, P55, P56, P57, P60, P61, P62, P63, P64, P65, P66, P67, P68, P69, P70, P71, P72, P73, P74, P78, P79, P83 and P114. `tests/test_test_timing.py` runs P58 in the existing `Test the checker` step and in the pre-push audit test suite; the weekly all-repo audit also runs P58 on every repository except the named entries in `config/test-timing-scan.json`, so it reports findings without failing the nightly workflow checker; `tests/test_check_time_fragility.py` tests P59 and runs it in the existing `Test the checker` step and the pre-push audit test suite; P59 also runs as its own step in `.github/workflows/pre-push-audit.yml` on this repository. `tests/test_schedule_map.py` tests P60 in the existing `Test the checker` step, and `check_all.py` runs it on every checkout in the workflow checker. `tests/test_schedule_health.py` tests P61 in the existing `Test the checker` step, and `check_all.py` runs it on every checkout when a token is available; `.github/workflows/schedule-health.yml` runs the full 18-repo scan with the built-in token. `tests/test_heal_own_schedules.py` tests P62 and P63 in the existing `Test the checker` step, and `check_all.py` runs both on every checkout; `.github/workflows/heal-schedules.yml` runs the shared own-repo healer every 30 minutes with the built-in token. `tests/test_shared_drift_p65.py` tests P65 in the existing `Test the checker` step, and `.github/workflows/pre-push-audit.yml` runs P65 every Wednesday at 10:33 UTC and by hand on fresh clones of all 18 contract repositories. `tests/test_gate_timeout.py` tests P66 in the existing `Test the checker` step, and `check_all.py` runs P66 on every checkout. `tests/test_preflight_guard.py` tests P67 in the existing `Test the checker` step, and `check_all.py` runs P67 on the canonical checkout. `tests/test_flake_guard.py` tests P68 in the existing `Test the checker` step, and `check_all.py` runs P68 on the canonical checkout. `tests/test_rehearsal_guard.py` tests P69 in the existing `Test the checker` step, and `check_all.py` runs P69 on the canonical checkout. `tests/test_report_guard.py` tests P70 in the existing `Test the checker` step, and `check_all.py` runs P70 on the canonical checkout.
P10 is in `scripts/check_hook_drift.py` and P21 in `scripts/check_checker_drift.py`;
both compare one file with the canonical copy in this repo, and the nightly run calls them.
P22 is in `scripts/check_self_check_drift.py`; it compares every repo's self-check template
copy with the canonical `scripts/self_check.py` in this repo, renders the template
against that repo's committed `.github/workflows/self-check.yml`, and requires the copy
for every repo the contract marks with the `self-check` need. A repo without
`.github/workflows/self-check.yml`, `.github/self-check/self_check.py` or the contract
`self-check` need skips an app-only `scripts/self_check.py` (K-40).
The scheduled workflow checker runs twice a day (03:23 and 15:23 UTC) and prints one plain
`Copy drift: <repo> ...` line for each repository flagged by P10, P21, P22 or P57. Exact one-line
`cp` fixes for each drifted file are in `docs/SERVICE-RUNBOOK.md` under `## Drifted copies`;
`tests/test_copy_drift_schedule.py` fails if the schedule, a comparison or the plain lines are removed.
P23 is in `scripts/check_ci_audit_drift.py`; it compares every action pin in a repo's root
`ci-audit.yml` with the pins for the same action in its `.github/workflows/*.yml` files, so the
root template cannot go stale when Dependabot updates a canonical workflow.
P24 is in `scripts/check_action_pin_agreement.py`; it reads every action in the canonical
`.github/workflows` files and requires one full 40-character SHA for each action in all of them,
even when the root `ci-audit.yml` template does not use that action.
P25 is in `scripts/check_workflow_state.py`; it reads every canonical `.github/workflows` file
and requires a one-line `# Purpose:` and one `# State:` line in the file itself. A `live`
workflow must have a trigger other than `workflow_dispatch`; a `gated` workflow must name the
switch or secret it waits on in a `# Gate:` line; a `parked` workflow must name what would bring
it back in a `# Bring back:` line. A real exception belongs in
`.github/workflow-state-exemptions.txt`, one line per workflow as
`.github/workflows/<file>.yml | <reason>`; an exemption without a reason or for a missing
workflow is a finding. P25 findings appear in the Monday audit for every repo. The nightly run
enforces P25 on pre-push-audit first; the other 17 repos are listed for the owner and will be
enabled after their state lines land.
P26 is in `scripts/check_schedule_freshness.py`; it reads every workflow with an
`on.schedule` trigger, works out the expected period from its cron, and reads the newest
completed run on `main` with one API call per workflow (no pagination). A run inside two
periods is `fresh`; a run older than two periods is `stale` and names its age; a failed or
unavailable answer is `unknown` and prints one plain line naming the workflow and the reason.
Only `stale` fails the check, except that an `unknown` caused by a failed API call while a
token is available is also a finding. Without `GH_TOKEN` the API part is skipped with a plain
line, no new secret is needed, and a repo with no schedules passes. P26 runs only on the
nightly schedule in the checker loop; pushes and manual runs pass `--skip-p26`.
P27 is in `scripts/knowledge_check.py`; it reads `plans/knowledge/ci-causes.md` and the
P rule table in this README. Every K entry must have Seen, Symptom, Cause, Evidence,
Fixed by, Did not work, Prevention and Status; Status is open or closed; K numbers must
be unique and have no gaps (K-5, K-6, K-84 and K-85 are reserved in ci-causes.md); the P list has
no gaps, duplicate ids or malformed rows; every rule names a script wired into
`scripts/check_all.py` (or a separate workflow/test harness); and every entry names a
checker rule Pn or `Guard: manual - <one-line reason>`. It writes and checks
`reports/no-automated-guard.md`, newest manual entry first, never writes the report
when a finding exists, and reports stale files, extra sections or missing rows.
P28 is in `scripts/check_test_customers.py`; it reads every Python file under `tests/`
and fails when a test builds a path to the live `customers/` folder, names a real
customer folder, or calls a customer reader without a temporary customers folder. A
copy of `customers/EXAMPLE-owner-repo` and a path under a temporary folder are allowed.
Every finding names K-20 and the prevention rule: use a temp folder or fixture, and keep
`EXAMPLE-` out of customer counts, status output and strict overdue checks.
P29 is in `tests/test_workflow_writers.py`; every scheduled workflow that pushes to
`main` uses concurrency group `status-writers-main` on each pushing job and retries the
push once after a refusal.
P30 is in `scripts/operations_check.py`; `docs/OPERATIONS.md` and `docs/SERVICE-RUNBOOK.md`
name `.github/workflows/customers-watch.yml` and `scripts/customers_watch.py`, and the
workflow calls the report script. The check fails when any is missing.
P31 is in `tests/test_customers_watch.py`; `scripts/customers_watch.py` keeps the
monthly price in one `MONTHLY_PRICE` constant, each new monthly report has a
`Payment:` line that says `$19.77 due for <YYYY-MM>`, or `paid` when the ledger
shows that month paid, and each report has a mail body next to it under the customer
`reports/` folder. The mail header says `Status: ready to send. Not sent.` and the
body has a subject, the month, the payment line with the PayPal and Cash App links
from `PAYMENT_LINKS`, the report attached line and the cancel line, with no
internal names, paths, workflow names, tokens or card data. The tests fail when
the line, mail body, paid or cancelled case,
`EXAMPLE-` skip, or reports-folder confinement is missing.
P32 is in `tests/test_owner_dues.py`; `scripts/owner_dues.py` lists every real
customer folder except `EXAMPLE-`, opens one issue per month assigned to KingVacua
with the amount due from `MONTHLY_PRICE` and the total due, and opens no second
issue when one already exists. The tests fail when the list, skip, duplicate guard,
no-customer line, or workflow and docs references are missing.
P33 is in `scripts/hardening_rules.py`; when the nightly checker clones
`KingVacua/VacuaInterval`, it requires `.github/workflows/book-vacua-registry-baseline.yml`
to run `refresh_registry.py --check` and requires `test_refresh_registry.py` to
contain `test_stale_source_commit_fails_even_when_sources_match_head`. A finding names K-19.
P34 is in `scripts/hardening_rules.py`; it rejects a range-plus-step (`a-b/s`) in the
minute or hour field of a `schedule:` cron (`9-54/15`, `3-23/6`, `0-23/6`). GitHub can
run such a cron once and then stop. List the values (`9,24,39,54`, `3,9,15,21`) or use
the wildcard step (`*/6`). A finding names K-15 and the exact cron field.
P35 is in `scripts/operations_check.py`; every customer monthly report
`reports/<YYYY-MM>.md` has a matching `reports/<YYYY-MM>-mail.txt` with the
ready-to-send header, subject, due or paid payment line from `MONTHLY_PRICE`,
report attached line and cancel line, and no internal terms. A missing mail body
or a bad mail body fails with K-26. `scripts/owner_dues.py` also lists any missing
mail body in the owner dues issue under `Mail body missing: <path>`.
P36 is in `scripts/check_workflow_commands.py`; it reads every `.github/workflows/*.yml`
file and fails when a `run:` line expands an untrusted GitHub event field inline with
`${{ ... }}`. Put the value in an `env:` variable and use `"$VAR"` in the shell. A true
exception is one line in `.github/workflow-command-allowlist.txt` as
`<file> | <field> | <reason>`; an entry without all three parts or one that matches
nothing fails. `--clones DIR` also checks every repository in the contract that has a
readable checkout in DIR. A finding names K-25 and the field. An unreadable,
oversized, outside-repository-symlinked, malformed or missing-`jobs:` workflow gives
one plain finding naming its path while the other files are still checked.
P37 is in `scripts/check_workflow_permissions.py`; it reads every `.github/workflows/*.yml`
file and fails every workflow-level write scope (`write`, `write-all` or a top-level
permissions mapping with `write`), naming the file, line and scope. Absent top-level
permissions, `permissions: {}`, and read-only top-level scopes pass. Job-level write
scopes pass because a job may need the access its own steps call. `--clones DIR` also
checks every repository in the contract that has a readable checkout in DIR. A finding
names K-13 and the scope. The nightly run checks P37 on every repository in
`check_all.py`.
P38 is in `scripts/check_workflow_arguments.py`; it reads every `.github/workflows/*.yml`
`run:` command that calls a script under `scripts/` with `python3`, reads that script's
`argparse` parser, and rejects arguments argparse would reject: a top-level option after
its subcommand, an unknown option, a missing option value or required argument, extra
positional arguments, and an unknown subcommand. Booleans and value flags may appear in
any order. `--clones DIR` also checks every repository in the contract that has a
readable checkout in DIR. A finding names the file, line, command and K-18.
P39 is in `scripts/check_workflow_secrets.py`; it reads every workflow step that calls a
script under `scripts/` with `python3`, reads that script's token behavior, and fails only
when a required guard on a non-built-in secret env var wraps a step whose scripts need no
token (and work on public data) or treat the token as optional, or when a workflow comment
marks that optional token as required (`# Requires: GH_TOKEN` or `# Needs: GH_TOKEN`).
Write steps, warning-only guards, optional guards (`if [ -n ... ]`), the built-in
`GITHUB_TOKEN` and unclear scripts are left alone. `--clones DIR` also checks every
repository in the contract that has a readable checkout in DIR. A finding names the file,
line, exact reason and K-9.
P40 is in `scripts/find_live_breaks.py`; it reads the 18 repositories from
`uptime/repos.txt`, asks GitHub for each repo's newest completed runs on `main`, and counts
a failed run as live only when its conclusion is `failure`, `timed_out` or
`startup_failure` AND its head SHA equals the current head of `main`. The shared check
function `is_live_break(run, head_sha)` returns false for an old-commit failure.
`.github/workflows/live-breaks.yml` runs every 30 minutes and by hand with `dry_run`
(`--dry-run`), opens one issue per repo with marker `live-break:<owner>/<repo>` naming
the commit, run URL and failed jobs, adds one short comment and closes the issue when
main is green again, and reopens a closed issue only for a new break
(`tests/test_live_breaks.py`).
`scripts/quota_failure.py` is the shared K-30 classifier used by `find_live_breaks.py`,
`learn_causes.py`, `open_repeat_issues.py` and `ecosystem_report.py`. A failed job or
run is marked as API quota only when its failure line matches a GitHub rate-limit
message (HTTP 403 or 429 with a rate limit, a secondary rate limit, or API rate limit
exceeded); a test assertion or build error that mentions the API stays a real failure.
Live-break and repeat-failure detection skip quota runs with one plain line, and the
weekly ecosystem report and monthly learned-causes report list a separate quota count
so real causes stay visible. Only a real token or a runner with its own quota removes
the public API limit entirely.
P41 is in `scripts/check_gate_tools.py`; it reads every `.github/workflows/*.yml`
file and every Python script in the checkout. It fails only when a step runs
`pytest`, `ruff`, a Python script that imports `pytest`, or the audit gate (with
root tests that import `pytest`) without an earlier step in the same job
installing that tool on an Ubuntu runner image that does not ship it, or when a
Python script catches an import error for `pytest` or `ruff` and falls back to
another test runner such as `unittest` instead of failing loud with a line
naming the missing tool. Install steps in the same step, requirements and
project extras count; composite or unknown actions, literal `if: false` jobs
and steps, non-Ubuntu or dynamic runners, runner-shipped tools, dynamic or
unreadable installs, and missing or unparsable scripts are skipped. `--clones DIR`
also checks every repository in the contract that has a readable checkout in
DIR. A finding names the file, line, tool, exact reason and K-3.
P42 is in `scripts/check_doc_commands.py`; it reads `README.md`,
`docs/OPERATIONS.md` and `docs/SERVICE-RUNBOOK.md` when they exist and checks
that every `scripts/<name>.py` exists, every `python3 scripts/<name>.py ...`
example uses flags the script accepts, every `docs/...`, `tests/...`,
`plans/...` and `reports/...` path exists, every workflow file named exists,
and every `KingVacua/<repo>` name exists in `uptime/repos.txt`. Placeholder
examples in fenced blocks check only the script name and flags; output paths
and run artifacts are skipped; ambiguous lines are skipped silently. `--clones DIR`
also checks every repository in the contract that has a readable checkout in
DIR and prints one line per checkout with the finding count. A finding names
the doc file, line, missing item and reason.
P43 is in `scripts/check_workflow_yaml.py`; it reads every `.github/workflows/*.yml`
file and fails when a line at column 1 is not a `key:` pair, a comment, a blank
line or a YAML document marker, or when the workflow has no `on:` trigger or no
non-empty `jobs:` mapping. Flow-style root documents are skipped. `--clones DIR`
also checks every repository in the contract that has a readable checkout in
DIR. A finding names the file, line and K-28.
P44 is in `scripts/check_workflow_shell.py`; it reads every `.github/workflows/*.yml`
file and fails when a step that runs under `sh` (a container job with no shell
override, or a step or job that sets `shell: sh`) uses a `set` command with
`pipefail`. A step or job with `shell: bash` passes, as do comments, echoes,
non-container default bash steps and steps without pipefail. `--clones DIR` also
checks every repository in the contract that has a readable checkout in DIR. A
finding names the file, line, job, step and K-29. An unreadable, oversized,
outside-repository-symlinked, malformed or missing-`jobs:` workflow gives one plain
finding naming its path while the other files are still checked.
P45 is in `scripts/check_workflow_git.py`; it reads every `.github/workflows/*.yml`
file and checks three git shapes. In this repo and in every `self-check.yml`, a
step that runs `git push` after a checkout with `persist-credentials: false` must
set `git config --local http.https://github.com/.extraheader` before the first
push and unset it after the last push, and must not use `GIT_CONFIG_*` env for
the push. Every step that runs `git commit` must run `git add` earlier in that
step (after the previous commit if there is one). Every step that runs
`git commit`, `git rebase` or `git pull --rebase` must have all four identity
env keys (`GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL`, `GIT_COMMITTER_NAME`,
`GIT_COMMITTER_EMAIL`) in workflow, job or step env, or set
`git config user.name` and `git config user.email` earlier in the step.
Comments and echoed lines are skipped; a real command after an echo on the same line
is still checked. `--clones DIR` also checks every repository in the contract that
has a readable checkout in DIR. A finding names the file, line, job, step and K-35,
K-36 or K-37. An unreadable, oversized, outside-repository-symlinked, malformed or
missing-`jobs:` workflow gives one plain finding naming its path while the other
files are still checked.
P46 is in `scripts/check_self_check_guard.py`; it checks repositories that have
`.github/workflows/self-check.yml` or `.github/self-check/self_check.py`, and
skips an app-only `scripts/self_check.py` (K-40). Every `self_check.py` copy must pick the dispatch
target from the workflow `file` field, not the display `name`; in this repo
`tests/test_self_check.py` must keep `test_a_display_name_with_a_space_never_reaches_the_url`.
Every local `.github/self-check/*.py` script named by a repo's `self-check.yml`
must exist. When `self-check.yml` stages `status`, an earlier `mkdir -p` or
`os.makedirs(..., exist_ok=True)` in the script must create the folder.
`--clones DIR` also checks every repository in the contract that has a readable
checkout in DIR. A finding names the file, line and K-34 or K-38; an app
script named `scripts/self_check.py` without a self-check workflow or local copy
is skipped (K-40).
P47 is in `scripts/check_vacuainterval_registry.py`; it skips repositories that
have neither `ecosystem/registry.json` nor `ops/hosted-gate/checks/faults.py`.
Every `.github/workflows/*.yml` or `*.yaml` file needs one card in
`ecosystem/registry.json`, and every card must name a workflow file that exists.
Each card needs `kind`, `lane`, a valid `tier` (`self-serve`, `auto-fix-review`
or `owner-only`), `reads` and `writes` lists, and valid `may_call`/`called_by`
lists when present. Every direct local `uses: ./.github/workflows/<file>` must
be in the caller's `may_call`, every `may_call` must name a real call, and each
`called_by` entry must match the actual callers. A workflow with any write
scope or `git push` must have a non-empty `writes` list. The reviewed `WRITERS`
set in `ops/hosted-gate/checks/faults.py` must equal the workflows that declare
`contents: write` (or `write-all`) or run `git push`. `--clones DIR` also checks
every repository in the contract that has a readable checkout in DIR. A finding
names the file, line and K-32. Manual review remains for the meaning of each
read/write tag, API or secret-backed writes not visible in the permissions
block, and the tier choice.
P48 is in `scripts/check_privileged_writers.py`; it skips repositories that
have neither `ecosystem/registry.json` nor `ops/hosted-gate/checks/faults.py`.
A workflow is a privileged writer when its registry writes include an
environment secret (`environment-secret`), a branch write (`branch`), or a
`main`/ref write through the GitHub API, or when its file contains a secret
write or a GitHub API update to `main` (even without registry marks). For each
one, the privileged write job must run only on `workflow_dispatch`. Read-only
`push` or `pull_request` check jobs may remain only when every job that can
perform a privileged write has `if: github.event_name == 'workflow_dispatch'`;
schedule, `workflow_run` and other triggers fail. The registry tier must be
`owner-only`. The workflow must carry a plain review note, in the registry card
`note` field or a `# Review note:` comment, naming what it writes and which
token or secret it uses. When the declared permissions block is narrower than
the recorded writes, the finding includes that permissions block as evidence.
`--clones DIR` also checks every repository in the contract that has a readable
checkout in DIR. A finding names the file, line, workflow and K-32.
P49 is in `scripts/check_roles_bot.py`; it skips repositories that do not have both `roles_check.py` and `.github/dependabot.yml` (or `.github/dependabot.yaml`). When a repository has both, `roles.json` must list the GitHub Actions bot actor `dependabot[bot]` as a member whose role has `*` so Dependabot pull requests that update `.github/workflows` action pins pass the role check instead of failing every run with `roles.json: member 'dependabot[bot]' is not listed (missing role)` (K-39). `--clones DIR` also checks every repository in the contract that has a readable checkout in DIR. A finding names the file, line and K-39.
P50 is in `scripts/check_playwright_runner.py`; it reads every workflow in a checkout and fails a job that installs Playwright browsers (`npx playwright install`, `playwright install-deps`, `python -m playwright install`, or a Playwright install action) on `ubuntu-latest` or another unpinned runner unless the workflow or repository pins Playwright 1.61.0 or later, which supports Ubuntu 26.04. Jobs that do not install Playwright browsers, literal `if: false` jobs and steps, reusable workflow jobs, container jobs, and jobs pinned to a supported image such as `ubuntu-24.04` pass; unclear dynamic runners and versions are skipped. `--clones DIR` also checks every repository in the contract that has a readable checkout in DIR. A finding names the file, line, job, runner and K-46.
P51 is in `scripts/check_dependabot_manifest.py`; it reads `.github/dependabot.yml` (or `.github/dependabot.yaml`) when it exists and fails only when an `updates:` entry enables the `github-actions` ecosystem and the repository has no `.github/workflows/*.yml` or `*.yaml` file and no root `action.yml` or `action.yaml`. Repositories with no Dependabot config, or with a config that does not list `github-actions`, pass; an unreadable or unparsable config is skipped. `--clones DIR` also checks every repository in the contract that has a readable checkout in DIR. A finding names the repo, file, line and K-60.
P52 is in `scripts/check_unittest_discover.py`; it reads every workflow step that runs `python -m unittest discover` or `python3 -m unittest discover` and checks the start directory that command discovers (`-s` when given, else `tests` when present). The start directory is accepted when it has `__init__.py`, or when its test files and nested test folders are importable by that discover command; a top-level directory `-t` requires `__init__.py` in the start directory, and nested test folders need `__init__.py` at every level below the start directory. Repositories without unittest discover, pytest-only steps, directories with no test files, nested folders that are their own project (for example with `pyproject.toml`), dynamic paths and missing working directories pass. `--clones DIR` also checks every repository in the contract that has a readable checkout in DIR. A finding names the repo, workflow file, line and missing `__init__.py` (K-58).
P53 is in `scripts/check_workflow_paths.py`; it reads every workflow step `run:` command and fails a token that starts with `scripts/`, `tests/`, `tools/`, `projects/`, `game/`, `app/` or `hooks/`, or ends in `.py`, `.sh` or `.gd`, when the path is absent from the checkout. URLs, globs, variables, pattern option values, inline `python -c` and shell `-c` code, quoted heredoc bodies, generated temp files, other-repository or pinned-ref checkout folders and unparsable commands are skipped. It follows a literal working directory, `cd` and same-repository `path:` checkout folders. `--clones DIR` also checks every repository in the contract that has a readable checkout in DIR. A finding names the repo, workflow file, line, command and missing path (K-55).
P54 and P55 are in `scripts/check_workflow_shape.py`. P54 fails a checker or test workflow whose `push` or `pull_request` `paths:` filter matches only `.github/` paths when the repository has code outside `.github/`. P55 fails one job that repeats the same script with the same arguments, the same test or checker command, or the same step command. Heredoc bodies, comments, shell control lines, calls to the same script with different arguments, mutually exclusive `if:` steps and literal `if: false` steps pass. `--clones DIR` also checks every repository in the contract that has a readable checkout in DIR. A finding names the file, line, job and K-71.
P56 is in `scripts/check_workflow_names.py`; it scans `.github/workflows/*.yml` and `*.yaml` and fails a file whose name starts with `apply-`, `__apply-`, `import-` or `__red_runs_import` unless `.github/workflow-name-allowlist.txt` lists it with a one-line reason. A stale entry, a duplicate entry, an entry without a reason and an entry whose name needs no exception also fail. No current workflow needs an entry, so the allowlist is empty; `docs/WORKFLOW-INVENTORY.md` lists all 25 current workflow files and the retired apply/import names from Actions history. `--clones DIR` also checks every repository in the contract that has a readable checkout in DIR. A finding names the file or allowlist line and K-72.
P57 is in `scripts/check_shared_drift.py`; it reads the machine-readable table `config/shared-files.json`, which lists every file shared between repositories with its canonical path, copy path, comparison (`exact` byte for byte or `render` from the canonical template) and the repositories that must carry it. It compares every listed repository, prints one plain line per difference naming the file, repository and reason, and fails when a listed file is missing, differs or does not render, when a repository carries a shared-file copy the table does not list for it, or when the table is malformed, names an unknown repository or repeats a file and repository. The table covers the pre-push hook, `install.sh`, `.pre-push-audit.conf.example`, `scripts/check_workflows.py`, `.github/self-check/check_template.py`, `scripts/self_check.py`, `scripts/heal_missed_schedules.py`, `.github/workflows/heal-schedules.yml`, `.github/workflows/self-check.yml` and `.github/workflows/self-check-template.yml`, `scripts/alert_guard.py` (`exact`) and `.github/workflows/alert-guard.yml` (`schedule`, same bytes except the one cron minute, which must be unique per repository). `--clones DIR` checks every contract checkout in DIR. A finding names the file, repository and reason (K-73).
P65 is in `scripts/check_shared_drift.py` and runs in `.github/workflows/pre-push-audit.yml` every Wednesday at 10:33 UTC and by hand. It reads `config/shared-files.json` and, for every copy path in the canonical list, checks every contract repository that has a file at that path, not only the repositories listed under that entry. It compares bytes exactly with canonical `KingVacua/pre-push-audit` main, or renders `.github/workflows/self-check.yml` from its template, fails with repository, path and byte difference when a copy differs, fails when a repository has an existing copy at a shared path but is not listed under that entry, reports only and never edits another repository. It prints one summary line, for example `ok (18 repos, 132 copies, 0 drift)`. The `schedule` comparison accepts only a different minute in the single cron line, and P65 fails when two carriers share a cron minute. Clone the 18 contract repositories fresh and run it with:

```bash
python3 scripts/check_shared_drift.py . --repo-name KingVacua/pre-push-audit --clones clones --table config/shared-files.json --canonical-dir . --contract contract/contract.json --p65
```

Sync a drifted copy through one small pull request after `python3 scripts/check_all.py <repo> --repo-name KingVacua/<name> --skip-p26` passes. Details are in `docs/audits/shared-drift-check.md`.

P66 (`CI-GATE-TIMEOUT-AND-NESTED-E2E`, K-86) is in `scripts/check_gate_timeout.py` and runs in `scripts/check_all.py` on every checkout. In a repository with `scripts/check_all.py`, a job that runs the full gate must set `timeout-minutes` to at least 20 minutes and strictly more than the gate's own rule timeout (`RULE_TIMEOUT` or `DEFAULT_RULE_TIMEOUT`), and an end-to-end test under `tests/` that runs `scripts/check_all.py` nested must pass `CHECK_ALL_SKIP_TESTS=1` so only the inner test step is skipped. Repositories without `scripts/check_all.py` are skipped. `--clones DIR` checks every contract checkout in DIR. A finding names the file, line, job and K-86. Run it with:

```bash
python3 scripts/check_gate_timeout.py . --repo-name KingVacua/pre-push-audit --clones clones
```
P67 is in `scripts/check_preflight_guard.py` and runs in `scripts/check_all.py` on the canonical repository. It fails when `scripts/pr_preflight.py` is missing or empty, when `.github/workflows/pr-preflight.yml` is missing, when the workflow has no `on.schedule` trigger, or when no job runs `scripts/pr_preflight.py --all-repos`. Other repositories and checkouts without the canonical contract are skipped; malformed workflow YAML is left to P43. A finding names the file, line and K-78. Run it with:

```bash
python3 scripts/check_preflight_guard.py . --repo-name KingVacua/pre-push-audit
```
P68 is in `scripts/check_flake_guard.py` and runs in `scripts/check_all.py` on a checkout that carries `contract/contract.json`. It fails when `scripts/flake_ledger.py` is missing or empty, when `plans/knowledge/flakes.json` is missing or not a JSON object with a `flakes` list of objects, when `.github/workflows/flake-ledger.yml` is missing or has no `on.schedule` trigger, or when no job runs `scripts/flake_ledger.py --all-repos`. Checkouts without the canonical contract are skipped; malformed workflow YAML is left to P43. A finding names the file, line and K-76. Run it with:

```bash
python3 scripts/check_flake_guard.py . --repo-name KingVacua/pre-push-audit
```
P69 is in `scripts/check_rehearsal_guard.py` and runs in `scripts/check_all.py` on a checkout that carries `contract/contract.json`. It fails when `scripts/rehearsal_safety.py` or `tests/test_rehearsal_hardening.py` is missing or empty, when a required safety helper or hardening break test is missing, when any of the six K-70 scripts is missing or empty, does not set `sys.dont_write_bytecode = True` before importing `rehearsal_safety`, reads the host clock, or misses the required safety calls. Checkouts without the canonical contract are skipped. A finding names the file, line and K-70. Run it with:

```bash
python3 scripts/check_rehearsal_guard.py . --repo-name KingVacua/pre-push-audit
```
P70 is in `scripts/check_report_guard.py` and runs in `scripts/check_all.py` on a checkout that carries `contract/contract.json`. It fails when `scripts/report_safety.py` or `tests/test_report_scripts_hardening.py` is missing or empty, when a required safety helper or hardening break test is missing, when any of the five K-69 scripts is missing or empty, does not import `report_safety`, misses the shared plain argument parser or redacting text helper, has no shared bounded reader, or misses its required id, output and atomic-write helpers. Checkouts without the canonical contract are skipped. A finding names the file, line and K-69. Run it with:

```bash
python3 scripts/check_report_guard.py . --repo-name KingVacua/pre-push-audit
```
P71 is in `scripts/check_site_payload_guard.py` and runs in `scripts/check_all.py` on a checkout that carries `contract/contract.json`. It fails when `config/site_payload.json` is missing, not valid JSON, has no contracts, misses a required text field, or has a `site_commit` or `site_blob_sha` that is not a 40-character lowercase hex SHA; when a pinned fixture is missing or empty, does not keep its two header lines in step with the manifest pin, or has a body whose git blob SHA differs from the manifest pin; when `scripts/check_site_payload.py` or `tests/test_site_payload.py` is missing or empty, loses a required loader, validator, live check, `--live` flag, fetch infrastructure failure path or stale-fixture and fetch-infrastructure break tests; or when `.github/workflows/site-payload-drift.yml` is missing, loses its `push` or `schedule` trigger, or does not run `scripts/check_site_payload.py --live`. Checkouts without the canonical contract are skipped; malformed workflow YAML is left to P43. A finding names the file, line and K-67. Run it with:

```bash
python3 scripts/check_site_payload_guard.py . --repo-name KingVacua/pre-push-audit
```
P72 is in `scripts/check_gdscript_gate.py` and runs in `scripts/check_all.py` on any checkout that carries a Godot workflow. It fails when the workflow has no parsed `gdscript` job or no steps, when the job does not install an exact pinned `gdtoolkit==X.Y.Z`, when it does not run `gdparse` over `game`, makes `gdparse` advisory with `continue-on-error`, or loses `gdlint game` or `gdformat --check game`, or when a `res://...gd` script named by the workflow is missing or empty. Other checkouts without a Godot workflow are skipped; malformed workflow YAML is left to P43. A finding names the file, line and K-65. Run it with:

P73 is in `scripts/check_job_permissions.py` and runs in `scripts/check_all.py`. It reads every workflow and the local steps and scripts each job runs, works out the token scopes each job needs (issues read and write, release write, package upload, pull request comment, checks and actions read), and compares them with the job token from the top-level and job `permissions:` blocks, where an unlisted scope is `none`. It fails when a job reads issues with no `issues` grant, needs a write scope it lacks, has no `permissions:` block while the workflow sets a top-level list, uses `write-all`, or grants more than its steps use. A workflow with no `permissions:` anywhere and no API step passes, and file reading, tests and builds need no extra scope. `tests/test_job_permissions.py` tests each refusal, the fixed `KingVacua/automations` `3808e6d` fixture (must pass), the old `eb8fc017` fixture (must fail naming `digest`) and the CLI. The sweep of the other 17 repositories is in `docs/audits/job-permissions.md`; P74 cleared 72 findings in 16 repositories and synced the `self-check-template.yml` job block to Orca, VacuaInterval and automations, and P76 removed the last P73 skip after `KingVacua/vacua-site` PR #120 passed, so `check-workflows.yml` now enforces P73 for every repository. `tests/test_check_all.py` fails if any skip for a repository comes back.
P74 is in `scripts/check_run_cancellation.py` and runs in `scripts/check_all.py`. It reads every `.github/workflows/*.yml` and `*.yaml` file and reports every workflow-level or job-level `concurrency` block whose `cancel-in-progress` is true and whose `group` is keyed on a ref (`github.ref`, `github.ref_name`, `github.head_ref` or `github.base_ref`) with no commit id. A key that carries `github.sha` (or another commit id such as `github.event.pull_request.head.sha`) passes, and `cancel-in-progress: false` or a group with no ref key passes; malformed workflow YAML is left to P43. Findings name the repo, file, line, job or workflow, the `group:` line and K-90. `tests/test_run_cancellation.py` has the ref-only, job-level, `github.ref_name`/`github.head_ref`, sha-key, cancel-false, non-ref, CLI and `check_all` skip tests. The fleet sweep is in `docs/audits/run-cancellation.md`: 35 findings in 17 repositories, 33 fixed in 16 repositories in P75, and the last 2 in `KingVacua/vacua-site` fixed by PR #120. P77 removed the last `--skip-p74`, so `check-workflows.yml` now enforces P74 for every repository and `tests/test_check_all.py` fails if any skip for a repository comes back. Run it with:

```bash
python3 scripts/check_run_cancellation.py <repo-root> --repo-name KingVacua/<repo>
```
P78 is in `scripts/check_scheduled_concurrency.py` and runs in `scripts/check_all.py`. It reads every `.github/workflows/*.yml` and `*.yaml` file with a `schedule` trigger and reports a workflow-level `concurrency` group that has no ref key (`github.ref`, `github.ref_name`, `github.head_ref` or `github.base_ref`). The exact group `status-writers-main` passes because P29 requires it for scheduled writers to `main`, `.github/workflows/self-check.yml` passes because P64 and the P22 template set its group, a workflow with no concurrency block is left to P13 and malformed YAML to P43. Findings name the repo, file, line, the `group:` line and K-92. `tests/test_scheduled_concurrency.py` has the fixed-group, string-group, ref-key, P29/P64 exemption, narrow-exemption, no-concurrency, malformed-YAML, CLI, `check_all` and shipped-workflow tests. The fleet sweep is in `docs/audits/scheduled-concurrency.md`: 50 scheduled workflows with a fixed group across 9 repositories; 20 are governed by P29 or P64, 30 are P78 findings in 5 repositories, 12 were fixed in `pre-push-audit`, and 18 remain in 4 repositories for their owner chats. Run it with:

```bash
python3 scripts/check_scheduled_concurrency.py <repo-root> --repo-name KingVacua/<repo>
```
P79 is in `scripts/check_workflow_permissions.py` and runs in `scripts/check_all.py`. It reads every `.github/workflows/*.yml` and `*.yaml` file and reports when a workflow has no top-level `permissions:` block, when the workflow or a job declares `permissions: write-all`, or when a top-level or job-level scope is `write` but the scope is not in the script's explicit write allowlist (`actions`, `checks`, `contents`, `deployments`, `issues`, `pages`, `pull-requests`, `statuses`) or no step uses that write. Evidence is the job's steps and the actions they call, using the P73 step and script model plus page deploy actions and `statuses` and `deployments` endpoints; a top-level write scope is judged against every step in the file and a job-level write scope against that job's steps. The allowlist is a constant in the script, not a list in any workflow. Findings name the repo, file, line and K-93. `tests/test_workflow_permissions_p79.py` has the missing-block, read-only, write-all, unused-write, allowlist, evidence, CLI, `check_all` and shipped-workflow tests. Run it with:

```bash
python3 scripts/check_workflow_permissions.py <repo-root> --repo-name KingVacua/<repo> --rule P79
```
P83 is in `scripts/check_workflow_timeouts.py` and runs in `scripts/check_all.py`. It reads every `.github/workflows/*.yml` and `*.yaml` file and reports every job that runs steps and has no `timeout-minutes`, or sets it to a value other than a plain integer from 1 to 60 (0, a negative number, a decimal, a quoted or non-numeric string, an expression or a value above 60). A job at exactly 60 passes. A reusable-workflow call job (`uses:` with no steps of its own) and a job guarded with `if: false` (also `False`, `'false'`, `0` or `${{ false }}`) are skipped; a workflow with no jobs has nothing to report and malformed YAML is left to P43. Findings are `<repo>/.github/workflows/<file>.yml:<line>: P83 job "<job id>" has no timeout-minutes (or is above 60)` at the job id line and name K-95. `tests/test_workflow_timeouts.py` has the missing-value, above-60, exactly-60, zero, negative, string, reusable-job, `if: false`, no-jobs, multi-job, CRLF, malformed-YAML, CLI, clones, `check_all` and shipped-workflow tests. Run it with:

```bash
python3 scripts/check_workflow_timeouts.py <repo-root> --repo-name KingVacua/<repo>
```

P84 is in `scripts/alert_guard.py` and runs in `.github/workflows/alert-guard.yml`. It reads the open code scanning alert list and the open Dependabot alert list for this repository with GET requests only, prints both counts and the alert numbers, exits 1 when either count is above 0 and exits 2 when the check itself cannot run. `--dry-run --code-count N --dependabot-count M` compares fake counts with 0 without a network call and fails the same way; `tests/test_alert_guard.py` proves the zero, code-only, Dependabot-only and both-nonzero cases, paging, API errors and the workflow shape. The workflow is read-only, uses only `contents: read`, `security-events: read` and `vulnerability-alerts: read` with top-level `permissions: {}`, has a concurrency group with the ref key, and runs every Monday in the 09:00 UTC hour with one minute per repository (pre-push-audit at 09:29 UTC) and by hand. All 18 contract repositories carry the guard under P87. Run it with:

```bash
python3 scripts/alert_guard.py --dry-run --code-count 2 --dependabot-count 1 --code-numbers 14,15 --dependabot-numbers 7
```

```bash
python3 scripts/check_gdscript_gate.py <repo-root> --repo-name owner/name
```
P58 is in `scripts/check_test_timing.py`; it scans Python test files under `tests/` (not `tests/fixtures/`) and GDScript files under a `tests/` folder (including `game/tests/`). `--all-repos --contract contract/contract.json [--clones DIR] [--scan-config PATH]` scans every contract repository except the named exclusions in `config/test-timing-scan.json`; the one current exclusion is `KingVacua/VacuaInterval-RiftWardens`, with the reason in that entry, and it comes out when RiftWardens passes `check_test_timing.py`. The weekly all-repo audit runs P58 per repository and reports findings; the 2026-12-27 scan is in `plans/knowledge/test-timing-scan.md`. It fails a raw `sleep` call or a wall-clock measurement with `time.monotonic`, `time.perf_counter`, `time.process_time` or `time.time` in Python, and `OS.delay_msec`, `OS.delay_usec`, `Time.get_ticks_msec`, `Time.get_ticks_usec`, `Time.get_unix_time_from_system`, `OS.get_ticks_msec` or `OS.get_ticks_usec` in GDScript. A reviewed exception must carry `# P58 allowed: <reason>` on the same line; a marker without a reason fails. P58 runs in its own step on this repository, so it adds no work to the all-repo nightly loop. `scripts/repeat_tests.py` runs the full suite in a row; the default is 20 runs so a flaky test is seen before merge. A P58 finding names the test file, line and K-75 or K-150.
P59 is in `scripts/check_time_fragility.py`; it scans Python test files under `tests/` (not `tests/fixtures/`) and fails a real sleep (`time.sleep`, `sleep(` or `asyncio.sleep`) or a subprocess call that can run long when the test sets a step timeout below the named threshold (`--threshold`, default 1 second); a subprocess bounded below the step timeout passes. It also fails any test that sets one timeout for all steps while a step sleeps. It reports one plain line per finding with file, line, sleep or subprocess and timeout, exits 1 on findings, and supports `--json` and `--all-repos --contract contract/contract.json` for read-only cross-repo scans. P59 runs as its own step in `.github/workflows/pre-push-audit.yml` and in the nightly `workflow checker` through its existing `Test the checker` step (`tests/test_check_time_fragility.py` checks this repository), so findings in other repositories do not fail the nightly run. The 2026-12-20 scan of all 18 contract repos is in `plans/knowledge/time-fragility-scan.md`; P59 findings in that scan were 0 across 257 test files. A P59 finding names the test file, line and K-77.
P60 is in `scripts/schedule_map.py`; it reads every `.github/workflows/*.yml` and `*.yaml` file in the 18 contract repositories through the GitHub API, one bounded tarball call per repository with a 30 second timeout and 32 MiB cap. It expands every cron line to UTC `(hour, minute)` pairs (`*`, lists, ranges and steps), flags two workflows in one repository that share a minute, prints one plain line per clash with repo, both files, minute and cron text, and prints a per-repo busiest-minute table. It prints one plain line for each unparsable file or API failure and never treats one as clean. `--json` is for the ledger and `--repo` scans one repository. `scripts/check_all.py` runs P60 locally on every checkout so the workflow checker runs it across all 18 repositories; P17 stays as it is. The first live run on 2026-12-20 found 1 clash across the 18 repositories, in this repository between `.github/workflows/heartbeat.yml` (`2,17,32,47 * * * *`) and `.github/workflows/schedule-reliability.yml` (`17 6 1 * *`) at 06:17 UTC; `schedule-reliability.yml` moved to `18 6 1 * *`, and the following scan found 0 clashes, 0 parse errors and 0 API errors. Details are in `docs/SCHEDULE-MAP.md`. A P60 finding names the files, minute, cron text and K-79.
`scripts/pr_preflight.py` runs the canonical checker against an open pull request before merge: it fetches the PR's changed files with the GitHub API, applies them to a scratch copy of fresh main, compares scratch findings with fresh main, and prints only new findings with file and line. `--all-repos --contract contract/contract.json` scans every open PR in the 18 repos and keeps one owner issue titled `Open pull request preflight findings` updated in place with PR link, finding and last-seen day. `.github/workflows/pr-preflight.yml` runs it every 6 hours at minute 56 UTC and by hand; the workflow never pushes, comments on another repo or merges, and its `issues: write` scope is for its own ledger issue only. K-78 is the cross-repo schedule clash between `vacua-site` `live-watch.yml` and `audit-poll.yml` found after merge; the pre-merge run is the prevention, and P67 guards the workflow and script wiring.
A run of these drift checks that stops with an error prints a P10, P21, P22, P23, P24, P25, P42, P43, P44, P45, P46, P47, P48, P49, P50, P51, P52, P53, P54, P55, P56 or P57 finding, and the
nightly step prints one too, so a broken run fails the nightly run and never looks clean.
The nightly run treats an error in P1–P20 the same way: a crash in `check_all.py` prints a
`P1-P20` finding, and the step prints one when the run fails without a finding. The Monday
audit writes the same finding into its report and fails the run. The nightly contract step
fails when `contract.py` exits with
any code other than 1: 1 only means a need is still open.
The Monday audit also runs the achievement calculator; a failure there stops the run before it
updates the issue.

Reserved P numbers: P75, P76, P77, P85, P86, P89, P90, P91, P92, P93, P94, P95, P96, P100, P101, P102, P103, P104, P105. P75, P76, P77, P85 and P86 are reserved task slots with no new rule; P89-P96 are earlier task slots with no row in this prevention rule table (P90-P93 name the Repository Organizer scripts and report merge, P94-P96 name knowledge, survey and process-guard work); P100-P105 are earlier task slots with no row in this table (P100 and P101 fixed process-guard findings in owner repositories, P102 extended P88 with the scheduled `workflow_dispatch` rule, P103 left the remaining process-guard findings for their owner chats, P104 hardened P71 and P105 added K-113); P80 was the hardening tests for P79, P82 was the hardening tests for P81, and they added no new rule.

| Rule | Check |
| --- | --- |
| P1 | A check must match a marker, not exact content text. |
| P2 | Every `uses:` action is pinned to a full 40-character SHA. |
| P3 | Every pip requirement is pinned with `==`. |
| P4 | Every shell script a workflow runs is mode 100755 in git. |
| P5 | A later step that needs an earlier step checks that it ran. |
| P6 | A test job runs where its package is importable. |
| P7 | A `paths:` filter includes the test files it gates. |
| P8 | A step that needs a token fails when the token is empty. |
| P9 | A change that touches only `.github/workflows/**` starts a job on a pull request and on a push to main. |
| P10 | A repo's `hooks/pre-push-audit.sh` matches the canonical copy. A check that cannot run fails the nightly run (`check_hook_drift.py`). |
| P11 | Every workflow has a `permissions:` block, at the top or on every job. |
| P12 | Every job has `timeout-minutes`, unless it calls a reusable workflow with `uses:` at job level. |
| P13 | Every workflow has `concurrency:`; a job that writes never sets `cancel-in-progress: true`. |
| P14 | A checkout in a job that never pushes sets `persist-credentials: false`. |
| P15 | No secret on a command line: a secret comes from `env:` only, and no step echoes one. |
| P16 | A step that guards on a secret names that secret in its failure message. |
| P17 | No two scheduled workflows in one repo start on the same minute. |
| P18 | A repo that depends on a `schedule:` has a keepalive: a file or a job that writes `.github/keepalive.md`, or a scheduled job that commits. |
| P19 | Every `uses:` pinned to a SHA carries the release in a comment, for example `# v4.2.2`. |
| P20 | Every test class and test function in a repo is one the runner collects: a class starts with `Test` or subclasses `unittest.TestCase`, and a test function sits in a `test_*.py` or `*_test.py` file. |
| P21 | StepOne's `scripts/check_workflows.py` matches the canonical copy, and it is present. A check that cannot run fails the nightly run (`check_checker_drift.py`). |
| P22 | Every repo with a self-check template has a copy that matches the canonical `scripts/self_check.py`, and it renders the same `.github/workflows/self-check.yml` as its committed file; every repo the contract marks with the `self-check` need must have the template. Repos without a self-check workflow, `.github/self-check/self_check.py` or that need skip an app-only `scripts/self_check.py` (K-40). A check that cannot run fails the nightly run (`check_self_check_drift.py`). |
| P23 | Every action pin in the root `ci-audit.yml` template is a full 40-character SHA and matches the pin for that action in the canonical `.github/workflows` files. A check that cannot run fails the nightly run (`check_ci_audit_drift.py`). |
| P24 | Every action used in the canonical `.github/workflows` files is pinned to one full 40-character lowercase SHA in all of them, even when the root `ci-audit.yml` template does not use that action. A check that cannot run fails the nightly run (`check_action_pin_agreement.py`). |
| P25 | Every canonical workflow declares a one-line `# Purpose:` and a `# State: live`, `gated` or `parked` in its own file. A `live` workflow has a trigger other than only `workflow_dispatch`; a `gated` workflow names its switch or secret in `# Gate:`; a `parked` workflow names what would bring it back in `# Bring back:`. An explicit exemption in `.github/workflow-state-exemptions.txt` (`workflow | reason`) passes. A check that cannot run fails the nightly run (`check_workflow_state.py`). |
| P26 | Every workflow with a `schedule:` trigger has a newest completed run on `main` inside two cron periods (`fresh`); older than two periods is `stale` and names its age; an unavailable answer is `unknown` with one plain line naming the workflow and reason. Only `stale` fails, plus `unknown` when a token was available and the API call failed. No `GH_TOKEN` skips the API with a plain line and passes; a repo with no schedules passes. P26 uses one API call per workflow, no pagination, and stops with a clear line at the rate limit (`check_schedule_freshness.py`). |
| P27 | Every K entry in `plans/knowledge/ci-causes.md` has Seen, Symptom, Cause, Evidence, Fixed by, Did not work, Prevention and Status; Status is `open` or `closed`; K numbers are unique with no gaps except reserved K-5/K-6; every entry names checker rule `Pn` or `Guard: manual - <one-line reason>`; a Guard script exists in `scripts/`; every `scripts/check_*.py` script is named by a K entry (or listed with a reason in `CHECK_SCRIPTS_WITHOUT_ENTRY`, `NON_GUARD_CHECK_SCRIPTS` or `KNOWN_DUPLICATE_CHECK_SCRIPTS` in `knowledge_check.py`); a synced copy in the old format is flagged with a re-sync hint; a manual guard note names no automated P rule or existing check script; the P rule list has no gaps, duplicates, malformed rows or unwired scripts; and `reports/no-automated-guard.md` matches the manual entries, newest first, with no write on findings (`knowledge_check.py`). |
| P28 | No test in `tests/` reads the live `customers/` folder or real customer data from the repo. Build a temporary folder with a copy of `customers/EXAMPLE-owner-repo` or a small fixture, and keep `EXAMPLE-` out of customer counts, status output and strict overdue checks. A finding names K-20 and the rule (`check_test_customers.py`). |
| P29 | Every scheduled workflow that pushes to `main` or the `status` branch uses concurrency group `status-writers-main` on each pushing job and retries the push once after a refusal (`tests/test_workflow_writers.py`). |
| P30 | `docs/OPERATIONS.md` and `docs/SERVICE-RUNBOOK.md` name `.github/workflows/customers-watch.yml` and `scripts/customers_watch.py`, and the workflow calls the report script; `operations_check.py` fails when any is missing. |
| P31 | Every new monthly customer report has a `Payment:` line with `$19.77 due for <YYYY-MM>` from `MONTHLY_PRICE` or `paid`, and a `<YYYY-MM>-mail.txt` body sits next to it under the customer `reports/` folder with a ready-to-send, not sent header, subject, payment line with the PayPal and Cash App links from `PAYMENT_LINKS`, report attached line and cancel line, no internal terms or card data; cancelled months get no report, `EXAMPLE-` folders are skipped and no file is written outside `reports/` (`tests/test_customers_watch.py`). |
| P32 | `scripts/owner_dues.py` and `.github/workflows/owner-dues.yml` open one issue per month for real customer folders, skip `EXAMPLE-`, use `MONTHLY_PRICE`, assign KingVacua, and open no duplicate; `tests/test_owner_dues.py` checks the list, skip, second run, no-customer line, and workflow and docs references. |
| P33 | When the nightly checker clones `KingVacua/VacuaInterval`, `.github/workflows/book-vacua-registry-baseline.yml` must run `refresh_registry.py --check` and `test_refresh_registry.py` must contain `test_stale_source_commit_fails_even_when_sources_match_head`; a finding names K-19 (`hardening_rules.py`). |
| P34 | No minute or hour field in a `schedule:` cron uses a range with a step (`a-b/s`). List the values or use the wildcard step (`*/6`); a finding names K-15 (`hardening_rules.py`). |
| P35 | Every customer monthly report `reports/<YYYY-MM>.md` has a matching `reports/<YYYY-MM>-mail.txt` holding the ready-to-send header, subject, due or paid payment line from `MONTHLY_PRICE`, report attached line and cancel line with no internal terms; `owner_dues.py` lists each missing mail body under `Mail body missing: <path>` in the monthly issue; a finding names K-26 (`operations_check.py`). |
| P36 | No `run:` block expands an untrusted GitHub event field (`github.event.issue.title`, `github.event.issue.body`, `github.event.comment.body`, `github.head_ref` and similar) inline with `${{ ... }}`. Put the value in an `env:` variable and use `"$VAR"` in the shell. A true exception is listed in `.github/workflow-command-allowlist.txt` as `<file> | <field> | <reason>`; a stale or unreasoned entry fails (`check_workflow_commands.py`). |
| P37 | No workflow-level `permissions:` block grants a write scope (`write`, `write-all` or a top-level mapping with `write`). Set top-level `permissions: {}` or read-only scopes and grant write scopes on the job that needs them; job-level write scopes pass. A finding names K-13 and the scope (`check_workflow_permissions.py`). |
| P38 | Every workflow `run:` command that calls a script under `scripts/` passes arguments its `argparse` parser accepts: top-level options come before the subcommand, flags are known, option values and required arguments are present, positionals fit, and the subcommand exists. Findings name the file, line, command and K-18 (`check_workflow_arguments.py`). |
| P39 | A step that only runs scripts that need no token (and work on public data) or treat the token as optional has no required guard on a missing secret env var, and workflow docs (`# Requires:` or `# Needs:`) do not mark that optional token required. Write steps, warning-only guards, optional guards, built-in `GITHUB_TOKEN` and unclear scripts are skipped; findings name the file, line, reason and K-9 (`check_workflow_secrets.py`). |
| P40 | A failed run counts as a live break only when its conclusion is `failure`, `timed_out` or `startup_failure` AND its head SHA equals the current head commit of `main`; an old-commit failure is skipped. `find_live_breaks.py` exposes `is_live_break(run, head_sha)` for other scripts, and the live-breaks workflow opens one issue per repo for a live break and closes it when main is green again (`tests/test_live_breaks.py`). |
| P41 | A workflow step that runs pytest, ruff, a Python script that imports pytest or the audit gate with pytest-importing root tests must have an earlier step in the same job installing that tool when the Ubuntu runner image does not ship it, and a Python script must not catch an import error and fall back to another test runner such as `unittest` instead of failing loud with a line naming the missing tool. Install steps, requirements files and project extras pass; composite actions, literal `if: false` jobs and steps, non-Ubuntu or dynamic runners, runner-shipped tools, unclear installs and unreadable scripts are skipped; findings name the file, line, tool, reason and K-3 (`check_gate_tools.py`). |
| P42 | `README.md`, `docs/OPERATIONS.md` and `docs/SERVICE-RUNBOOK.md` name only scripts, flags, paths, workflows and repositories that exist. Placeholder examples in fenced blocks check only script names and flags; output paths and run artifacts are skipped; findings name the doc file, line, missing item and reason (`check_doc_commands.py`). |
| P43 | A workflow has a valid top level (no column-1 text that is not a `key:` pair, comment, blank line or document marker), an `on:` trigger and a non-empty `jobs:` mapping; a YAML syntax error or a missing required property names the file, line and K-28 (`check_workflow_yaml.py`). |
| P44 | A step that runs under `sh` (container job default shell or explicit `shell: sh`) does not use the bash-only `pipefail` option with `set`; add `shell: bash` or remove pipefail. Comments, echoes, bash steps and steps without pipefail pass; findings name the file, line, job, step and K-29 (`check_workflow_shell.py`). |
| P45 | In this repo and in every `self-check.yml`, a push step after a checkout with `persist-credentials: false` sets `git config --local http.https://github.com/.extraheader` before the first push and unsets it after the last push, without `GIT_CONFIG_*` env; every step with `git commit` has `git add` earlier in the same step; and every step with `git commit`, `git rebase` or `git pull --rebase` has all four git identity env keys or local `git config user.name` and `user.email` earlier in the step. Comments and echoes are skipped; findings name the file, line, job, step and K-35, K-36 or K-37 (`check_workflow_git.py`). |
| P46 | Every `self_check.py` copy picks the dispatch target from the workflow `file` field, not the display `name`, and this repo keeps `test_a_display_name_with_a_space_never_reaches_the_url`; every local `.github/self-check/*.py` script named by `self-check.yml` exists; and a workflow that stages `status` has a folder creation step or a script that calls `os.makedirs(..., exist_ok=True)`. Repos without a self-check workflow or `.github/self-check/self_check.py` are skipped, so an app-only `scripts/self_check.py` is not flagged (K-40); findings name the file, line and K-34 or K-38 (`check_self_check_guard.py`). |
| P47 | Every VacuaInterval workflow file has one card in `ecosystem/registry.json` and every card names a real workflow; card fields and tier are valid; `may_call` and `called_by` match direct local `uses: ./.github/workflows/<file>` calls; a workflow with a write scope or `git push` has non-empty `writes`; and reviewed `WRITERS` in `ops/hosted-gate/checks/faults.py` equals workflows with `contents: write` or `git push`. Repos without the policy files are skipped; findings name the file, line and K-32 (`check_vacuainterval_registry.py`). |
| P48 | A VacuaInterval privileged writer (`environment-secret`, `branch`, or a `main` GitHub API update from registry marks or workflow content) must run its privileged write job only on `workflow_dispatch` (read-only `push`/`pull_request` jobs are allowed only when every privileged job is dispatch-gated), use the `owner-only` tier, and carry a plain review note naming what it writes and which token or secret it uses; findings include the declared permissions block as evidence when it is narrower than the recorded writes and name the file, line, workflow and K-32 (`check_privileged_writers.py`). |
| P49 | A repository with `roles_check.py` and `.github/dependabot.yml` lists `dependabot[bot]` in `roles.json` with a role that grants `*` so Dependabot workflow action-pin pull requests pass the role check; findings name the file, line and K-39 (`check_roles_bot.py`). |
| P50 | A workflow job that installs Playwright browsers on `ubuntu-latest` or another unpinned runner fails unless the workflow or repository pins Playwright 1.61.0 or later, which supports Ubuntu 26.04; jobs that do not install Playwright browsers and jobs pinned to `ubuntu-24.04` pass; findings name the file, line, job, runner and K-46 (`check_playwright_runner.py`). |
| P51 | A repository whose `.github/dependabot.yml` (or `.yaml`) enables the `github-actions` ecosystem must have at least one `.github/workflows/*.yml` or `*.yaml` file or a root action manifest (`action` file with a `.yml` or `.yaml` suffix); repositories with no Dependabot config or without `github-actions` pass; findings name the repo, file, line and K-60 (`check_dependabot_manifest.py`). |
| P52 | A workflow step that runs `python -m unittest discover` or `python3 -m unittest discover` must use a test directory with `__init__.py` or one whose tests and nested test folders are importable by that discover command; repositories without unittest discover, pytest-only steps, directories with no test files and nested folders that are their own project pass; findings name the repo, workflow file, line and missing `__init__.py` for K-58 (`check_unittest_discover.py`). |
| P53 | A workflow `run:` command must not name a missing repository script or test file; tokens starting with `scripts/`, `tests/`, `tools/`, `projects/`, `game/`, `app/` or `hooks/`, or ending in `.py`, `.sh` or `.gd`, must exist; URLs, globs, variables, pattern values, quoted heredoc bodies and generated paths pass; findings name the repo, workflow file, line, command and missing path for K-55 (`check_workflow_paths.py`). |
| P54 | A workflow that runs a checker or test suite must not limit its `push` or `pull_request` `paths:` filter to files under `.github/` while the repository has code outside `.github/`; workflows that include a code path, have no path filter, or live in a docs-only repository pass; findings name the repo, workflow file, line, job and K-71 (`check_workflow_shape.py`). |
| P55 | One job must not run the same script with the same arguments, the same test or checker command, or the same step command twice; calls to the same script with different arguments, distinct scripts, heredoc bodies, shell control lines, mutually exclusive `if:` steps and literal `if: false` steps pass; findings name the repo, workflow file, line, job and K-71 (`check_workflow_shape.py`). |
| P56 | A default-branch workflow whose name starts with `apply-`, `__apply-`, `import-` or `__red_runs_import` fails unless `.github/workflow-name-allowlist.txt` lists it with a one-line reason; stale, duplicate, unreasoned or unneeded allowlist entries fail; findings name the workflow or allowlist line and K-72 (`check_workflow_names.py`). |
| P57 | Every shared file in `config/shared-files.json` matches the canonical copy byte for byte, or renders from the canonical template for `.github/workflows/self-check.yml`; a missing listed file, a different or non-rendering file, a shared-file copy the table does not list for that repository, and a malformed table entry or unknown repository are findings naming the file, repository and reason and K-73 (`check_shared_drift.py`). |
| P58 | A test file must not call a raw `sleep` or measure a wall-clock bound with `time.monotonic`, `time.perf_counter`, `time.process_time` or `time.time` unless the same line carries a reviewed `# P58 allowed: <reason>` marker; a marker without a reason fails; findings name the test file, line and K-75 (`tests/test_test_timing.py` runs `check_test_timing.py`). |
| P59 | A real sleep or an unbounded subprocess must not run inside a test whose step timeout is under the named threshold (default 1 second), and one step timeout must not apply to all steps while a step sleeps; bounded subprocesses pass; findings name the file, line, sleep or subprocess, timeout and K-77 (`tests/test_check_time_fragility.py` runs `check_time_fragility.py` in the workflow test step and `pre-push audit` runs it in its own step). |
| P60 | Two workflows in one repository must not fire at the same UTC `(hour, minute)`; each cron line expands `*`, lists, ranges and step values, the all-repo API map makes one bounded call per repository and prints one plain line per clash with repo, both workflow files, minute and cron text plus a per-repo busiest-minute table, prints a plain line for each unparsable file or API failure, exits non-zero on clashes or errors, supports `--json` and `--repo`, and P17 stays unchanged; findings name the files, minute, cron text and K-79 (`schedule_map.py`; `check_all.py` runs P60 on every checkout; see `docs/SCHEDULE-MAP.md`). |
| P61 | Every scheduled workflow in the 18 contract repos reports repo, workflow, cron, expected gap, last run time, last success time and state `OK`, `STALE` (last run older than 2 effective gaps plus 1 hour grace, never less than 2 hours for gaps of 1 hour or under, where the effective gap is the larger of the cron gap and the median of the three gaps from the four newest runs when four runs exist), `FAILING` (last 3 runs all failed), a workflow marked `# State: gated` with a `# Gate:` line is `OK` when its newest run was `skipped` by the gate, `NEVER RAN` (no run after at least one scheduled time passed since the file first landed on `main`), or `UNKNOWN` (API error); the expected gap and last scheduled time reuse `schedule_map`'s cron expansion, each workflow gets one bounded list-runs call on `main` with `per_page=5` and a short retry, a never-run workflow gets one bounded cached commit lookup per file, manual-only workflows are excluded, an unparsable cron prints one plain line without crashing, explained quiet jobs in `contract/schedule-health-allow.json` are hidden with a final summary line that gives the count and reasons, an allow entry with no reason or a healthy workflow fails, `--json`, `--repo` and `--allow-list` are supported, and the scan exits non-zero on visible `STALE`, `FAILING`, `NEVER RAN`, `UNKNOWN`, allow-list errors or errors; every comparison uses the single scan start timestamp with a one-minute future tolerance and no extra stale-boundary tolerance (K-171); findings name K-80 (`schedule_health.py`; `check_all.py` runs P61 when a token is available and `.github/workflows/schedule-health.yml` runs the full scan with the built-in token; see `docs/SCHEDULE-HEALTH.md`). |
| P62 | The shared own-repo schedule healer in `scripts/heal_missed_schedules.py --own-repo` and `.github/workflows/heal-schedules.yml` must run every 30 minutes (at least two firings per UTC hour, no gap over 30 minutes), heal only the repository it runs in (refuse a `--repo` that differs from `GITHUB_REPOSITORY`), read the local schedule map, dispatch a workflow only when its newest `main` run is completed and older than its expected cron gap, read recent runs without a completed-only filter and skip a workflow whose newest run is `queued` or `in_progress` (or another active status), never dispatch itself, keep a 60-minute cooldown in `status/heal.json`, offer `--dry-run` in the script and a boolean `dry_run` input in the workflow, print a checked/dispatched/skipped summary, use the built-in `GITHUB_TOKEN`, grant `actions: write`, `issues: write` and `contents: write` only on its own job, and create or update one issue titled `Missed schedule healing` with marker `<!-- schedule-heal-summary -->` in place only when it heals something; the six safety tests for healing one missed job, skipping a job inside its gap, refusing a second dispatch inside the hour, refusing a repo it does not own, skipping a newest queued run and skipping a newest in-progress run must exist; findings name K-81 and K-83 (`heal_missed_schedules.py`; `check_all.py` runs P62 on the canonical checkout). |
| P63 | Every repository carrying `.github/workflows/self-check.yml` must also carry `.github/workflows/heal-schedules.yml`, and the healer workflow must not use a cron minute that any other workflow in that repository uses on any day; the check reuses `schedule_map.scan_local_repo` and reports one finding per clashing workflow and minute-of-hour, naming the files, minute, cron text and K-82 (`check_heal_workflow.py`; `check_all.py` runs P63 on every checkout). |
| P64 | In `.github/workflows/self-check.yml`, a concurrency block must not set a cancelling `cancel-in-progress` value (only `false` or a non-cancelling value passes), and two jobs that can both run on `workflow_dispatch` must not share a job concurrency group; findings name the workflow file, line, job and K-83 (`check_workflow_shape.py`). |
| P65 | For every path in canonical `config/shared-files.json`, `scripts/check_shared_drift.py` must check every contract repository that has a file at that path, not only repositories listed under that entry. Compare bytes exactly with canonical `KingVacua/pre-push-audit` main (`render` only for templated `self-check.yml`). Fail with repository, path, and byte difference when a copy differs. Also fail when a repository has an existing copy at a shared path but is not listed under that entry. Never auto-edit another repository; sync through a PR after `scripts/check_all.py <repo> --repo-name KingVacua/<name> --skip-p26` passes. |
| P66 | In a repository with `scripts/check_all.py`, a workflow job that runs the full gate (`scripts/check_all.py`, a status run with `STATUS_INCLUDE_TESTS: '1'`, or `hooks/pre-push-audit.sh --check` when an end-to-end test runs the gate nested) must set `timeout-minutes` to at least 20 and strictly more than the gate's own `RULE_TIMEOUT` or `DEFAULT_RULE_TIMEOUT`; an end-to-end test under `tests/` that runs `scripts/check_all.py` nested must pass `CHECK_ALL_SKIP_TESTS=1`. Repositories without `scripts/check_all.py` are skipped; findings name the file, line, job and K-86 (`check_gate_timeout.py`). |
| P67 | In canonical `KingVacua/pre-push-audit`, `scripts/pr_preflight.py` must exist and not be empty, and `.github/workflows/pr-preflight.yml` must exist with an `on.schedule` trigger and a step that runs `scripts/pr_preflight.py --all-repos`; other repositories and checkouts without the canonical contract are skipped; malformed workflow YAML is left to P43; findings name the file, line and K-78 (`check_preflight_guard.py`; `check_all.py` runs P67 on the canonical checkout). |
| P68 | In a checkout with `contract/contract.json`, `scripts/flake_ledger.py` must exist and not be empty, `plans/knowledge/flakes.json` must be a JSON object with a `flakes` list of objects, and `.github/workflows/flake-ledger.yml` must exist with an `on.schedule` trigger and a step that runs `scripts/flake_ledger.py --all-repos`; other checkouts are skipped; malformed workflow YAML is left to P43; findings name the file, line and K-76 (`check_flake_guard.py`; `check_all.py` runs P68 on the canonical checkout). |
| P69 | In a checkout with `contract/contract.json`, `scripts/rehearsal_safety.py` must exist with its required safety helpers and `tests/test_rehearsal_hardening.py` must exist with its key break tests; each of the six K-70 scripts must exist, set `sys.dont_write_bytecode = True` before importing `rehearsal_safety`, avoid host clock reads, and call the required safety helpers, with `cancel_customer.py` using `rehearsal_safety.refuse`; other checkouts are skipped; findings name the file, line and K-70 (`check_rehearsal_guard.py`; `check_all.py` runs P69 on the canonical checkout). |
| P70 | In a checkout with `contract/contract.json`, `scripts/report_safety.py` must exist with its required safety helpers and `tests/test_report_scripts_hardening.py` must exist with its key fake-transport break tests; each of the five K-69 scripts must exist, import `report_safety`, use `safety.PlainArgumentParser`, `safety.safe_text`, a shared bounded reader, and its required id, path, distinct-output and atomic-write helpers; other checkouts are skipped; findings name the file, line and K-69 (`check_report_guard.py`; `check_all.py` runs P70 on the canonical checkout). |
| P71 | In a checkout with `contract/contract.json`, `config/site_payload.json` must list a contract with required fields, safe fixture path and 40-character lowercase hex site commit and blob pins; each pinned fixture must exist and match the manifest pins in its two header lines and in its body git blob SHA; `scripts/check_site_payload.py` must keep the manifest loader, fixture validator, live contract check, `--live` flag and `Site payload infrastructure failure` path for a fetch error; `tests/test_site_payload.py` must keep the key stale-fixture, live failure and fetch-infrastructure break tests; `.github/workflows/site-payload-drift.yml` must keep its `push` and `schedule` triggers and run `scripts/check_site_payload.py --live`; other checkouts are skipped; malformed workflow YAML is left to P43; findings name the file, line and K-67 (`check_site_payload_guard.py`; `check_all.py` runs P71 on the canonical checkout). |
| P72 | In a checkout with a Godot workflow, the workflow must parse, keep a `gdscript` job with steps, install an exact pinned `gdtoolkit==X.Y.Z`, keep a blocking `gdparse` run over `game`, keep `gdlint game` and `gdformat --check game`, and every `res://...gd` script named by the workflow must exist and not be empty; other checkouts are skipped; malformed workflow YAML is left to P43; findings name the file, line and K-65 (`check_gdscript_gate.py`; `check_all.py` runs P72 on every checkout with a Godot workflow). |
| P73 | Every workflow job must have the token scope its steps and the local scripts they call need, taking the top-level and job `permissions:` blocks together with an unlisted scope as `none`: a job that reads issues needs `issues: read`, a job that writes issues, comments on a pull request, writes a release or uploads a package needs that write scope, a job under a top-level list must have its own `permissions:` block, no workflow or job may use `write-all`, and a job must not grant more than its steps use; a workflow with no `permissions:` anywhere and no API step passes, and file, test and build steps need no extra scope; findings name the file, line, job and K-88 (`check_job_permissions.py`; `check_all.py` runs P73 on every checkout, and `check-workflows.yml` enforces it for every repository; `tests/test_check_all.py` fails if a P73 skip comes back). |
| P74 | Every workflow-level or job-level `concurrency` block whose `cancel-in-progress` is true and whose `group` is keyed on `github.ref`, `github.ref_name`, `github.head_ref` or `github.base_ref` must include a commit id in the key; a key such as `${{ github.workflow }}-${{ github.ref }}-${{ github.sha }}` passes, as does `cancel-in-progress: false` or a group with no ref key; findings name the repo, file, line, job or workflow, the `group:` line and K-90 (`check_run_cancellation.py`; `check_all.py` runs P74 on every checkout, and `check-workflows.yml` enforces it for every repository; `tests/test_check_all.py` fails if any skip for a repository comes back). |
| P78 | Every workflow with a `schedule:` trigger must use a workflow-level `concurrency` group that includes a ref key (`github.ref`, `github.ref_name`, `github.head_ref` or `github.base_ref`), except the exact group `status-writers-main` that P29 requires and `.github/workflows/self-check.yml` whose group P64 and the P22 template set; a workflow with no `concurrency:` block is left to P13 and malformed YAML to P43; findings name the repo, file, line, the `group:` line and K-92 (`check_scheduled_concurrency.py`; `check_all.py` runs P78 on every checkout, and `check-workflows.yml` enforces it for every repository). |
| P79 | Every workflow file in `.github/workflows/` must declare a top-level `permissions:` block; a file fails if it declares `permissions: write-all`, or if any top-level or job-level scope is `write` and the scope is not in the script's explicit write allowlist (`actions`, `checks`, `contents`, `deployments`, `issues`, `pages`, `pull-requests`, `statuses`) or no step uses that write; evidence is the job's steps and the actions they call, and malformed YAML is left to P43; findings name the repo, file, line and K-93 (`check_workflow_permissions.py`; `check_all.py` runs P79 on every checkout, and `check-workflows.yml` enforces it for every repository). |
| P81 | Every workflow file in `.github/workflows/` must not use a repository secret or variable the repository does not have (`secrets.NAME`, `secrets[NAME]`, `vars.NAME`) in a step that no `if:` and no `continue-on-error` protects; names come from the GitHub API with `GH_TOKEN` and are cached per repository for one run, `GITHUB_TOKEN` and jobs with `environment:` are exempt, and a missing token or a 403/404 API answer skips the repository; findings are `<repo>/.github/workflows/<file>.yml:<line>: P81 <secrets|vars> NAME is used but the repo does not have it` and name K-94 (`scripts/check_missing_secrets.py`; `check-workflows.yml` runs it as its own step for every repository). |
| P83 | Every job that runs steps must set `timeout-minutes` to a plain integer from 1 to 60 (60 or less passes; no value, 0, a negative, a decimal, a string, an expression or a value above 60 fails); a reusable-workflow call job (`uses:` with no steps of its own) and a job guarded with `if: false` are skipped, a workflow with no jobs has nothing to report, and malformed YAML is left to P43; findings are `<repo>/.github/workflows/<file>.yml:<line>: P83 job "<job id>" has no timeout-minutes (or is above 60)` at the job id line and name K-95 (`scripts/check_workflow_timeouts.py`; `check_all.py` runs P83 on every checkout, and `check-workflows.yml` runs it as its own step and for every repository). |
| P84 | A weekly read-only security alert guard in `.github/workflows/alert-guard.yml` runs every Monday in the 09:00 UTC hour with one minute per repository (pre-push-audit at 09:29 UTC) and by hand, with top-level `permissions: {}` and job scopes only `contents: read`, `security-events: read` and `vulnerability-alerts: read`, a concurrency group that includes `github.ref`, `cancel-in-progress: false`, and a job timeout of 60 minutes or less; it calls `scripts/alert_guard.py`, which reads both open alert lists with GET requests only, prints both counts and the alert numbers, exits 1 when either count is above 0 and exits 2 when the check itself cannot run; `--dry-run` with fake counts and fake alert numbers must fail the same way; findings name K-99 (`scripts/alert_guard.py`; `.github/workflows/alert-guard.yml` runs it weekly and by hand, and `tests/test_alert_guard.py` proves the comparison with fake counts). |
| P87 | All 18 contract repositories carry `.github/workflows/alert-guard.yml` and the byte-identical `scripts/alert_guard.py`, listed in `config/shared-files.json` as `alert-guard-script` (`exact`) and `alert-guard-workflow` (`schedule`); the schedule copy may differ only in the single cron minute, the canonical repository keeps `29 9 * * 1`, each other repository uses its own minute and no two carriers share a cron minute; `scripts/check_shared_drift.py` P57/P65 checks missing, unlisted and drifted copies and duplicate minutes, and findings name K-100. |
| P88 | The process guard runs on the twice-daily schedule, manually and on pull requests to `KingVacua/pre-push-audit` (watch-only: not required yet; it reports and fails while findings are open): `scripts/process_guard.py --organizer config/organizer.json` reads every repository in the organizer list (all 18, including a switched-off repository) through the GitHub API with GET requests only and prints one line per repository; every workflow file in `.github/workflows/` has a `concurrency:` group except a deploy or release workflow, every job has `timeout-minutes` except a reusable-workflow call job, the root `AGENTS.md` exists with a branch line, a pull request line, an all-jobs-pass line and a never-weaken line, and no workflow pushes to a protected branch except the known customer-report writers in `KingVacua/pre-push-audit`; it exits 1 on any finding, exits 2 when the check itself cannot run, and prints `ok (18 repos)` when clean; findings name K-105 (`scripts/process_guard.py`; `.github/workflows/check-workflows.yml` runs it in the `process-guard` job, and `tests/test_process_guard.py` proves each rule with a fake API). |
| P97 | A failed run or PR is classified into one of ten fixed classes (`flake-timing`, `missing-tool`, `missing-secret`, `permission`, `timeout`, `dependency-drift`, `oversized-file`, `data-or-db`, `real-code`, `unknown`), with one evidence line matched to a cause entry in `plans/knowledge/ci-causes.md` and a plan; only `flake-timing` (one rerun of the failed jobs, never a second attempt and never when a later success is recorded), `timeout` (a PR raising that one job's `timeout-minutes`, never global) and `missing-tool` (a PR adding the recorded install step to the workflow setup) heal, all other classes write a fix brief, a missing secret names the exact secret for the owner and never writes its value, and the five frozen guard-flagged repos never heal; `--preflight` runs on a PR's last commit, comments the verdict and plan once (a rerun never duplicates the comment) and is never a required check; `--runtime` checks the live site root, `/pricing` (`$9.77`) and `/fix-log` (using `curl --resolve vacuainterval.com:443:216.24.57.16` if DNS is odd) and classifies a broken response the same way; findings name K-106 (`scripts/failure_triage.py`; `.github/workflows/check-workflows.yml` runs it in `pr-failure-preflight` on pull requests and `runtime-check` on the schedule only; `tests/test_failure_triage.py` proves each class, heal boundary, preflight-once and runtime case). |
| P98 | Once a week (Monday 05:00 UTC, schedule and `workflow_dispatch`) `scripts/stale_recycler.py` reads the repositories in `config/recycle.json` (the first six are pre-push-audit, vacua-site, VacuaInterval, VacuaInterval-RiftWardens, Canon and GraphicNovel; the five frozen guard-flagged repositories are read-only) and turns stale work into useful material without deleting anything: remote branches merged or older than 30 days with no open PR, open PRs with no activity for 14 days, docs whose links or script/command paths no longer exist, files in an old format (legacy name or older JSON `schema_version`) and closed knowledge entries with no automated prevention rule each become a salvage note in `docs/salvage/<date>.md`, a triage line for the failure-triage class list, a knowledge entry draft for `plans/knowledge/ci-causes.md`, or a one-line safe-to-delete mention for Jermont to approve; it never calls a DELETE endpoint, never edits or opens PRs in the five frozen repositories (read-only; plain comments only when the token allows), opens one PR per writable repo or one combined pre-push-audit PR, catches each route failure and takes the next, keeps the token out of output, and records the real measured counts; findings name K-107 (`scripts/stale_recycler.py`; `.github/workflows/stale-recycler.yml` runs it weekly on the schedule only, and `tests/test_stale_recycler.py` proves the config, each stale kind, output counts, frozen read-only behavior and no-delete rule). |

| P99 | Every root `requirements.txt` in a non-frozen repository has only exact `==` pins: `scripts/process_guard.py` reads the file through the GitHub API with GET requests only and fails a bare requirement (`alpaca-py`) or a ranged one (`alpaca-py>=0.1`, `~=`, `<`, `>`, `!=` or a wildcard); findings are `requirements.txt:<line>: P99 unpinned requirement <name>` or `requirements.txt:<line>: P99 ranged requirement <requirement>`, comments, blank lines and `-r` option lines are skipped, and the five frozen read-only repositories are skipped; failure names K-108 (`scripts/process_guard.py` reads root `requirements.txt` in its existing `process-guard` job; `tests/test_process_guard.py::ProcessGuardTest.test_bare_requirement_fails_p99`, `test_ranged_requirement_fails_p99`, `test_exact_pins_pass_p99` and `test_frozen_repo_requirements_are_read_only_skipped_p99` prove the rule). |
| P106 | In `KingVacua/pre-push-audit` itself, a job that runs `pytest` must have an earlier step in the same job that installs the repository's `requirements.txt` (for example `python -m pip install -r requirements.txt`). The check scans every workflow, fails loud when a workflow file cannot be read, parsed or checked, skips other repositories, and passes on a clean tree; findings name the file, line, job, step and K-113 (`scripts/check_test_requirements.py`; `tests/test_test_requirements.py` proves the failing fixture and the passing workflow, `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` run it). |
| P107 | In `KingVacua/pre-push-audit` itself, the organizer host reads branch commits from `GET /repos/{owner}/{repo}/commits?sha=<branch>&per_page=1` with the branch URL-encoded by `urllib.parse.quote(name, safe="")`, and `.github/workflows/organizer-report.yml` captures the organizer command with `if ! output=$(...); then printf '%s\n' "$output"; exit 2; fi` so its error line is printed before exit 2. The guard fails a `/commits/{branch}` endpoint, a raw branch name, a bare `$(...)` capture or a dropped error print path, also requires the fake-transport test to have a branch with `/`, `#` and `+` and to raise on unexpected URLs, fails loud when a checked file cannot be read, parsed or checked, skips other repositories, and passes on a clean tree; findings name the file, line and K-102 (`scripts/check_organizer_commit_guard.py`; `tests/test_organizer_commit_guard.py` proves the wrong-endpoint, raw-branch and missing-print fixtures and the correct call, `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` run it). |
| P108 | A scheduled workflow in a target repository that needs a launch value must start with one shared launch gate as its first step after checkout. The gate must print one `SKIP <workflow>: needs <names>.` line naming every missing value, name every missing value in the step summary, exit 0 with no network call, and guard every later step on its ready output. The guard fails a missing value not named, network work before the gate, a skip while every value is set, an unguarded dependent step, a gated workflow with no skip step, a malformed shared catalog, an unreadable or malformed helper or workflow, and skips a repository with no shared launch gate; findings name the file, line and K-87 (`scripts/check_launch_gate.py`; `tests/test_launch_gate_guard.py` proves the five failure fixtures and the correct workflow, `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` run it). |
| P109 | A workflow step that redirects output to a log and captures `$?` or prints the log must turn outer errexit off with `set +e` before the redirected command, capture its exit code with `code=$?`, print the captured log before exiting, and check or return the captured code so a failure is never hidden. The guard fails a redirected command under outer `-e`, a missing exit capture, a missing log print, a print after exit, a captured code that is never checked or returned, and an unreadable, malformed or structurally broken workflow; a plain log writer with no capture or print is skipped; findings name the file, line and K-64 (`scripts/check_redirected_log_guard.py`; `tests/test_redirected_log_guard.py` proves the five failure fixtures and the correct workflow, `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` run it). |
| P110 | A workflow job that fetches, pulls or clones a `.bundle` file must build the bundle in the same job before the fetch (`git bundle create` or a base64 decode from part files), run `git bundle verify` on it before the fetch, guard a part-file glob with a check that fails when the glob matches no files, check a decoded bundle is non-empty with `[ -s <bundle> ]` before the fetch, and keep the matched part files in the branch with at least one match and no empty part. The guard fails a fetch with no same-job build, a missing or late verify, a missing part-glob guard, a missing non-empty check, a part glob that matches no files in the branch, an empty part file, a build in another job, and an unreadable, malformed or structurally broken workflow; a step with no bundle fetch is skipped; findings name the file, line and K-63 (`scripts/check_bundle_guard.py`; `tests/test_bundle_guard.py` proves each failure fixture and the correct workflow, `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` run it). |
| P111 | The scheduled adaptive workflow in `KingVacua/VacuaInterval` must keep its `schedule` trigger so a transient request failure stays retryable, and neither the workflow nor `projects/BOOK-VACUA/adaptive/automation.py` may add a broad retry that hides a real 4xx or test failure. The guard fails a missing `schedule` trigger, a test command hidden by a trailing OR-true suffix, `continue-on-error: true` or a retry loop, an HTTP retry with no 429/500/502/503/504 filter, a broad `except Exception` or bare `except` retry, missing adaptive files on `KingVacua/VacuaInterval`, and unreadable, malformed or structurally broken files; a repository with neither adaptive file is skipped; findings name the file, line and K-62 (`scripts/check_scheduled_retry_guard.py`; `tests/test_scheduled_retry_guard.py` proves each failure fixture and the correct and narrow-retry cases, `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` run it). |
| P112 | The BOOK-VACUA bridge smoke test in `KingVacua/VacuaInterval` must start the bridge and wait for `/readyz` to return HTTP 200 with JSON status `ready` before running the MCP probe, include the response code and body in the readiness failure, and the server must report `ready` with HTTP 200 only when readiness passes. The guard fails a smoke step with no earlier `bridge_core.py` step, a smoke script with no bridge start or bounded wait, a probe before `/readyz`, a readiness check missing HTTP 200 or JSON status `ready`, a readiness failure that does not raise `RuntimeError` with the response, a server with no `/readyz` or wrong ready/not_ready status code, missing bridge files on `KingVacua/VacuaInterval`, and unreadable, malformed or structurally broken files; a repository with none of the bridge files is skipped; findings name the file, line and K-61 (`scripts/check_bridge_ready_guard.py`; `tests/test_bridge_ready_guard.py` proves each failure fixture and the correct case, `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` run it). |
| P113 | The pre-push hook must treat pytest exit 5 (no tests collected) as "this repository has no Python tests": print one visible line saying no Python tests were found, record a SKIP row for the tests gate, and still block on exit 1, 2, 4, missing pytest and any failing Godot check. The guard fails a hook with no pytest selection, no unittest fallback, no failure path with `record FAIL "tests" "$label exited $STEP_STATUS"` and `show_failures "$STEP_OUT" 20`, no pytest exit-5 skip with `[ "$label" = "pytest" ] && [ "$STEP_STATUS" -eq 5 ]`, a skip without a SKIP row or visible line, or a skip placed after `if step_ok`; a repository without the hook is skipped (except the canonical one); findings name the file, line and K-121 (`scripts/check_godot_pytest_skip_guard.py`; `tests/test_godot_pytest_skip_guard.py` proves each failure fixture and the correct case, `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` run it). |
| P114 | A workflow step or check must not report failure when only the runner was slow: a `run:` step that measures elapsed wall time, compares it with a threshold and exits nonzero, returns nonzero, raises or asserts fails P114 unless the comparison line carries a reviewed `# P114 allowed: <reason>` marker (a marker without a reason fails); advisory timing logs and non-timing failures pass; findings name the workflow file, line and K-151 (`scripts/check_timing_failure_guard.py`; `tests/test_timing_failure_guard.py` proves each failure fixture and the correct case, `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` run it). |
| P115 | A shared-file carrier sync must pass three ordered checks: the sync branch exists and changes only a shared file for that repository plus expected generated docs; the target repository's own test command (package.json scripts.test, a Makefile test target or a pytest config) is detected and run in a fresh clone of the sync branch under a time cap; and after merge the newest main workflow runs on the new main SHA are read and fail on `failure`, `timed_out` or `startup_failure`. A second changed file, a missing test command, a red or incomplete main run, or a skipped step fails; a dry run only reads and prints each step, any of the 18 contract repos can be named, and a missing test command fails plainly with no merge (`scripts/carrier_sync_guard.py`; `tests/test_carrier_sync_guard.py` proves the extra file, missing command, red main run, dry run and self-break cases; `docs/RUNBOOK.md` documents the commands and the no-command path). |
| P116 | Every workflow with an `on: schedule:` trigger must also keep `workflow_dispatch:` so a person or the repository self-check can start it; findings name the workflow file, line, missing trigger and K-175 (`scripts/check_scheduled_dispatch.py`; `tests/test_scheduled_dispatch.py` proves the missing-dispatch failure, the dispatch case, a non-scheduled workflow and malformed YAML; `scripts/check_all.py` runs it on every checkout and `.github/workflows/check-workflows.yml` runs `check_all`). |

| P117 | Free run cap numbers in the current docs, source comments, source defaults and `tests/test_free_owner_run.py` cap assertions must match `config/free-owner-run.json`; a doc line that names a cap with a stale number fails with the file, line, cap name, doc value and real value, examples, placeholders and historical lines that quote a merged head or an old run are skipped, and a missing config file fails with a plain line naming it (`scripts/check_caps_drift.py`; `tests/test_caps_drift.py` proves the stale doc, stale test assertion, missing config, historical skip and correct file cases; `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` run it; K-196). |
| P118 | Every workflow file in `.github/workflows/` must parse as YAML, have a real `on:` trigger and a valid five-field schedule cron that can fire, have existing local reusable workflow paths and local action metadata files, declare reusable workflow inputs with required inputs supplied, define every step/job output and `needs:` job it names, and give a pushing, commenting or dispatching job a non-empty permissions block. A runner label used nowhere else that looks like a typo of a real GitHub label is a warning only and never fails. Read-only, no network; does not cover `run:` script semantics, external actions or workflows, every trigger filter, dynamic outputs or secrets (`scripts/check_workflow_liveness.py`; `tests/test_workflow_liveness.py` proves the good and unusual-legal-cron fixtures, every fault fixture, warning-only behavior, `--check`, `check_all` wiring and this repo clean; `scripts/check_all.py` and `.github/workflows/pre-push-audit.yml` run it, and `.github/workflows/check-workflows.yml` runs it through `check_all.py`; K-197). |
| P119 | Generated CI fix data and `docs/RUNBOOK.md` must match the knowledge note: every K rule from K-1 to the newest has an entry in `app/data/ci_fixes.json` and a rule id in `app/data/ci_fixes_state.json` (when those files exist), with no extra entry, no duplicate id, no numbering gap (reserved K numbers in the note are not gaps) and no mismatched title; each finding names the rule id. The check prints the source file, rule range, compared pairs and generated snapshots it cannot check automatically because they come from live GitHub data or an append-only ledger (`scripts/check_generated_drift.py`; `tests/test_generated_drift.py` proves the clean fixture, every drift fixture, `--check`, generator title transforms and `check_all` wiring; `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` run it; K-199). |

| P120 | No test may assert a hardcoded year, month or date string that production code derives from the clock; the expected value must come from the same clock rule, a fixed date argument or an injected clock, and a reviewed fixed fixture needs a clock pin or `# P120 allowed: <reason>`. The guard scans Python test files and clock-and-date production modules, fails each matching literal with the file, line and K-200, and checks that the affected keepalive test passes with the clock frozen at `2027-12-31 23:59 UTC` and `2028-01-01 00:01 UTC` (`scripts/check_date_rollover_guard.py`; `tests/test_date_rollover_guard.py` proves the violating, derived and pinned fixtures, the reverted keepalive case, reason markers, CLI behavior and `check_all` wiring; `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` run it; K-200). |

| P121 | Every script that reads customer folders or writes a money, report, ledger, cancel, mail, status or onboarding result must call the shared `owner_dues` helper (`is_skipped_folder`, `skipped_folders`, `list_customers` or `list_customers_for_month`) and must not build its own skip/filter logic or hardcode an `EXAMPLE-`, demo or KingVacua own-repo check. The guard scans production Python files, skips tests and the exact allow list with one-line reasons (`owner_dues.py`, the guard itself, index-only onboarding, rehearsal harnesses and sandbox), fails each finding with file, line and K-204, and is proved by `tests/test_money_filter_guard.py` (`scripts/check_money_filter_guard.py`; `tests/test_money_filter_guard.py` proves the copied fixture fails, the helper caller passes, the helper and allow-listed files are not flagged, the CLI output and a break test on a copied filter in `money_summary.py`; `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` run it; K-204). |

| P122 | `owner_dues.find_existing_issue` must treat any open or closed `owner-dues:<month>` marker issue as the month's existing issue, and `list_issues` must request `"state": "all"`. The guard reads `scripts/owner_dues.py`, fails a state filter in `find_existing_issue`, a missing `body_has_marker` call, a `list_issues` query without `"state": "all"`, or a changed `MARKER = "owner-dues:%s"` with file, line and K-205; a repository without `owner_dues.py` is skipped (`scripts/check_owner_dues_issue_guard.py`; `tests/test_owner_dues_issue_guard.py` proves the closed-skip and open-only fixtures fail, the clean fixture and absent file pass, the CLI output and a break test on the real `owner_dues.py`; `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` run it; K-205). |
| P123 | `owner_dues` must skip every folder whose repository owner is KingVacua, marked `"demo": true` in `customers/index.json`, or named `EXAMPLE-`, keep real outside customers billable, print `Skipped entries: %d (demo or own-repo, not billed).` on every dues issue body and no-customer line, and preserve the demo marker when `refresh_index` rebuilds the index. The guard reads `scripts/owner_dues.py`, `scripts/add_customer_from_request.py` and `customers/index.json` when present, fails a wrong `OWN_OWNER`, missing example/demo/own-repo skip, removed skipped count, dropped demo marker or unmarked KingVacua index entry with file, line and K-206; a repository without those files is skipped (`scripts/check_owner_dues_billing_guard.py`; `tests/test_owner_dues_billing_guard.py` proves the failing fixtures, clean fixture, CLI output and break tests on the real `owner_dues.py`, `add_customer_from_request.py` and `customers/index.json`; `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` run it; K-206). |
| P124 | `workflow_text.py` must keep strict parsing for inline flow maps with quoted values, multi-line flow collections, plain scalar continuations, a plain scalar under an empty key and anchored block scalars, and must keep raising `WorkflowParseError` on invalid quoted or flow YAML. `check_workflow_state.py` must call `load_yaml` with `strict=True`. `customer_scan._state_findings` must call `check_workflow_state.check_findings`, and `_state_finding` must keep the Medium `Workflow state needs attention` fallback. The guard reads those three scripts when present and fails with file, line and K-207; a repository without them is skipped (`scripts/check_customer_yaml_guard.py`; `tests/test_customer_yaml_guard.py` proves the failing fixtures, absent files, CLI output and break tests on the real `workflow_text.py`, `check_workflow_state.py` and `customer_scan.py`; `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` run it; K-207). |
| P125 | Both payment links must come from the one top-level `PAYMENT_LINKS` string constant in `scripts/customers_watch.py` and keep the exact PayPal and Cash App links. No production file may write either link by hand, the dead old PayPal address must not appear anywhere, and the PayPal handle must not appear in template or report text outside that constant. The guard fails with file, line and K-213, fails loud when a file cannot be read, and skips a repository without `scripts/customers_watch.py` (`scripts/check_payment_link_guard.py`; `tests/test_payment_link_guard.py` proves the clean fixture, hand-written links, dead address, handle text, missing or changed constant, unreadable file, CLI output and a break test on the real `owner_dues.py`; `scripts/check_all.py` and `.github/workflows/pre-push-audit.yml` run it; K-213). |

## Payment ledger

The payment ledger lives in the repo, one small JSON file per real customer and month at
`customers/<owner>-<repo>/payments/<YYYY-MM>.json`. `EXAMPLE-` folders and dotfiles are
skipped. The shape is:

```json
{
  "schema_version": 1,
  "customer": "<folder>",
  "month": "YYYY-MM",
  "amount": "19.77",
  "date": "YYYY-MM-DD",
  "note": "payment link reference"
}
```

`amount` is a two-decimal dollar string from `MONTHLY_PRICE`. `note` is free text only,
and the ledger never stores a card number, a bank number or anything like them. The
service never sends mail, opens or closes an issue, or charges money for a payment.

When a payment arrives, run:

```bash
python3 scripts/record_payment.py --customer <folder> --month YYYY-MM --amount 19.77 --date YYYY-MM-DD --note "payment link reference"
```

Add `--replace` to replace an existing record for that customer and month, or
`--dry-run` to check without writing.

A month counts as an earlier unpaid month (arrears) for an active real customer when it
is before the reference month, the customer's README `Start date` is that month or
earlier, a non-empty `reports/<YYYY-MM>.md` exists, and no valid ledger record exists for
that customer and month. The reference month itself is never counted as late while its
cycle is in progress. The total owed is the count of those months times the one
`MONTHLY_PRICE` constant. `payment_ledger.customer_arrears` and
`payment_ledger.arrears_state` answer this in one place.

`owner_dues.py` keeps its title and marker and adds one short line per customer that
owes from earlier months, naming those months and the total owed; the price, amount due
line and mail body stay unchanged. `money_summary.py` adds a paid or unpaid line per
customer for the month, the total collected and the total still due, then a line per
customer with earlier unpaid months and total owed, plus the total owed by everyone; an
unpaid current customer and an earlier unpaid debt line are not gaps. `check_money_cycle.py`
checks that every ledger file belongs to a real customer, matches the price and month,
has a valid date and shape, has no duplicate months, and that a paid month has its dues
and summary facts; it also checks every month named in an arrears line has a customer
report and no ledger record and that arrears totals equal the count times the monthly
price. A mismatch or a corrupt or misplaced ledger file is a finding; an unpaid month
stays a debt line, not a gap.

## Customer cancellation

A real customer may stop service with one small JSON file at
`customers/<owner>-<repo>/cancel.json`. The shape is:

```json
{
  "schema_version": 1,
  "customer": "<folder>",
  "month": "YYYY-MM",
  "date": "YYYY-MM-DD",
  "note": "plain reason"
}
```

`month` is the stop month (the first month service stops). `date` is the day the
cancellation was recorded, and `note` is free text only; the record never holds a
card number, a bank number or anything like them. `EXAMPLE-` folders and dotfiles
are skipped.

When a customer cancels, run:

```bash
python3 scripts/cancel_customer.py --customer <folder> --month YYYY-MM --date YYYY-MM-DD --note "plain reason"
```

Add `--dry-run` to check without writing, or `--undo` to remove the cancellation
and say so plainly. The script prints one plain line naming the customer and stop
month. It refuses with a nonzero exit and a plain line for an unknown customer, an
`EXAMPLE-` folder, a bad month or date, a missing field, a stop month before the
customer's first recorded month, and a customer already cancelled unless `--undo`
is given. Compact dates are normalized. It never deletes the customer folder, its
reports, its payments or its issues, never sends mail, never touches another repo,
and stores no card data.

A cancellation applies to its stop month and later. A cancelled customer is not
counted in `owner_dues`, `money_summary`, arrears or repeat unpaid reminders for
the stop month and later; earlier months still show what was owed or paid up to
the month before the stop month. `customers_watch` writes no new reports from the
stop month onward and keeps earlier reports. `check_money_cycle` checks that a
cancel file belongs to a real customer, has the right shape and valid month and
date, is not before the first recorded month, and that no month at or after the
stop month lists that customer as owing or as a customer in the dues issue, while
earlier months still may; a corrupt or misplaced cancel file is a finding.

Both rehearsals and the money self-break tests cover a customer cancelled after
paying, one cancelled while owing an earlier month, one cancelled before the
current month's dues run, a bad cancel file and an undo.

## Customer status

To see where every customer stands, run:

```bash
python3 scripts/customer_status.py --month YYYY-MM
```

Omit `--month` to use the current UTC month. The command reads the same
customer folders, README start dates, reports, payment ledger and cancel files
as the other money scripts through the shared helpers in `owner_dues`,
`money_summary`, `payment_ledger`, `customer_cancel` and `check_money_cycle`.
It skips `EXAMPLE-` and dotfile folders and prints one plain block per real
folder in folder name order: repository, folder, first month seen, last report
committed, last month paid and amount, month now due and amount, and one
standing line (`paid up`, `due this month`, `behind since <month>`, `cancelled
from <month>`, or `not started`). The totals section lists customers, active,
cancelled, paid current month, collected this month, due this month, and total
behind from earlier months; they match `money_summary` for the same month. Add
`--json` for the same facts in a stable shape or `--customer <folder>` to show
one customer only; an unknown or `EXAMPLE-` folder is refused. The script only
reads and prints: it never writes a file, opens or edits an issue, sends mail,
touches GitHub or stores card data. It exits nonzero with a plain line naming
the file only on a broken or corrupt ledger, cancel file or unreadable folder.
`--reports` keeps the older report-freshness view.

## Repo contract and message channel

`contract/contract.json` is the one list of what each repo must have. Every
wrong file, every missing file and every owner-only setting is written there
once, with a `when` (weekly, on-change or manual) and a `who` (bot or owner).

Every tool asks the same file, so nothing has to guess:

```bash
python3 scripts/contract.py check                 # the contract is consistent
python3 scripts/contract.py plan . --all          # what this checkout still needs
python3 scripts/contract.py state clones --out status/contract-state.json
python3 scripts/contract.py message               # the short notes only
python3 scripts/contract.py render . --out out/contract --dry-run
```

`state` writes `status/contract-state.json`: one list of open needs plus one
short message per reader, each with a due date. The nightly checker and the
Monday audit both write it and read it, so both report the same thing. `render`
writes the exact files into `out/contract/` with a `manifest.json`; it never
writes into a repo, and it never writes a protected path (the data path filters
in `my-device` and `vacua-inbox`).

See [contract/README.md](contract/README.md) for the schema and for how to add a
repo.

## Repository achievements

`scripts/achievements.py` is the achievement calculator. It reads the checkouts,
the repo contract and `achievements/catalog.json`. It gives each repo XP, a
level and one next step. An achievement that does not apply to a repo is left
out of its total: tests are left out for a repo with no code, and self-heal is
left out for a repo with no schedule. So every kind of repo has a fair level.

Levels: Starter (0%), Builder (25%), Operator (50%), Guardian (75%) and
Standard (100%). The next step is the first applicable achievement the repo has
not earned. When a repo has earned every achievement, the next step is the
first owner setting the contract still names.

```bash
python3 scripts/achievements.py calc clones/Orca
python3 scripts/achievements.py calc clones/Orca --json
python3 scripts/achievements.py report clones --out status/achievements.json --markdown reports/achievements.md
```

`report` scores every repo in the contract. `calc` scores one checkout and
prints its card. The weekly audit runs `report`, appends the scoreboard to the
weekly issue and the run summary, and uploads both files as artifacts. It keeps
the issue open while a repo has an unearned achievement, so the next step stays
visible. Change points, levels or checks only in `achievements/catalog.json`.

## Requirements

- bash 3.2+ (macOS default works), git 2.20+
- The trial-merge conflict prediction needs git 2.38+; older git falls back to
  a plain behind/ahead check with a warning.
