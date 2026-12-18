# Operations

This page is for running the system on an ordinary day. For a red check, use [RUNBOOK.md](RUNBOOK.md).

Times are America/Chicago. In winter (CST) they are as shown. In summer (CDT) add one hour; a time near midnight can move to the next day.

## What runs when

The table lists 41 scheduled triggers across 32 scheduled workflow files, plus one event-driven workflow (`customer-intake`) that has no schedule. Seven self-check files each have a 15-minute heal trigger and a monthly keepalive trigger.

`.github/workflows/customer-intake.yml` is event-driven, not scheduled: it runs only on `repository_dispatch` with event type `service-request` or manual `workflow_dispatch` with the same request fields. It is in the table because it commits a customer folder, but it is not counted in the 41 scheduled triggers or 32 scheduled workflow files. Firing the dispatch needs a token the site holds; that part is not done yet. Both `customer-intake.yml` and the manual `customer-onboard.yml` open one GitHub issue for Jermont when they create a new real customer folder; they skip `EXAMPLE-` folders and repeat no-op requests, use an existing money or customer label only, and fail loud after the folder commit if the issue cannot be opened.

| Repo | Scheduled thing | Local time (America/Chicago) | What it writes | If it does not run |
| --- | --- | --- | --- | --- |
| `KingVacua/pre-push-audit` | workflow checker (`.github/workflows/check-workflows.yml`) | nightly at 21:23 | Run summary and `status/contract-state.json` in the run; no commit. | No nightly rule report; P26 stale checks wait for the next night. |
| `KingVacua/pre-push-audit` | site payload drift (`.github/workflows/site-payload-drift.yml`) | daily at 08:27 | Run summary and one tracked issue; no commit. Fetches public `KingVacua/vacua-site` `app/intake.py` at `main`, fails when the pinned fixture is stale, and checks that the live payload keys match the customer intake fields. On drift it opens or updates one issue assigned to KingVacua titled `Site payload drift found (YYYY-MM-DD)` with marker `site-payload-drift`, comments only when facts change, and on a passing run comments on and closes the open issue. The check job has `contents: read`; only the issue job has `issues: write` and uses this repository's own `GITHUB_TOKEN`. Runs on each push to `main` and by hand too; separate from the blocking workflow checker. | No daily live check; the fixture check still runs in the workflow checker on every push. |
| `KingVacua/pre-push-audit` | ecosystem report (`.github/workflows/ecosystem-report.yml`) | Tuesday at 04:43 | `status/ecosystem-report.md` and `status/ecosystem-report.json` (committed), with failed-run counts separate from the GitHub API quota count; repeat-failure issues; `reports/repeat-issues.log` in the run. | Report stays old; repeat-failure issues are not opened. |
| `KingVacua/pre-push-audit` | red runs audit (`.github/workflows/red-runs.yml`, `scripts/red_runs.py`) | Sunday at 02:51 | `reports/red-runs.md` and `reports/red-runs.json` as a run artifact; no commit. Drops current main-head runs, billing failures (K-27) and quota failures (K-30), names known causes and P guards, marks approval-expired runs separately, comments on open issues for tracked known causes and opens one issue titled `Red runs audit: <YYYY-MM-DD>` (marker `red-runs-audit:<date>`, assigned to KingVacua) for a new group with no known cause; prints `No findings.` when clean; uses this repo's own token and needs no new secret. | No weekly red-runs audit and no issue for a new unknown group; run `red runs audit` by hand. |
| `KingVacua/pre-push-audit` | customer-intake (`.github/workflows/customer-intake.yml`) | event-driven: on a `service-request` dispatch or manual run (no schedule) | Customer folder, `state.txt`, `customers/index.json` and `FIRST-REPORT.md` (committed); prints the first report in the run summary; opens one issue for Jermont when a new real customer folder is created; a repeat request for the same repository is a plain no-op; no mail, payment or PR. | A site request waits for a manual run; the site token for the dispatch is not set up yet. |
| `KingVacua/pre-push-audit` | customer-trial (`.github/workflows/customer-trial.yml`) | day 1 at 00:37 | No repo file; prints one line per repo. | No monthly comparison; a worse repo is not flagged until next month. |
| `KingVacua/pre-push-audit` | customers-watch (`.github/workflows/customers-watch.yml`, `scripts/customers_watch.py`) | day 1 at 01:13 | `customers/<owner>-<repo>/reports/<YYYY-MM>.md`, `.json`, and `-mail.txt` (committed); writes only under that customer `reports/` folder; the report has `Payment: $19.77 due for <YYYY-MM>.` or `Payment: paid for <YYYY-MM>.`; the mail body header says `Status: ready to send. Not sent.` with a subject, due or paid line, report attached line, cancel line and no internal terms or payment link; the workflow sends no mail; skips a customer cancelled from the stop month onward and keeps earlier reports. | No current-month customer report; `customer_status.py --reports` and the weekly report show a missing-month notice. |
| `KingVacua/pre-push-audit` | owner-dues (`.github/workflows/owner-dues.yml`, `scripts/owner_dues.py`) | day 1 at 01:45 (after customers-watch) | One GitHub issue for the month, assigned to KingVacua; no commit. Adds one short line per customer that owes from earlier months, naming those months and the total owed, while the price, amount due line and mail body stay unchanged. Earlier months count when they are before the reference month, the customer folder was active that month, a monthly report exists and no payment is recorded; the reference month is never counted as late. Exits nonzero when a customer README price is wrong, an existing mail body lacks the ready-to-send header, subject, due or paid payment line, report attached line or cancel line, has an internal term, or an existing open issue is missing a customer. A closed issue is not reused. A customer cancelled for that month or earlier is not listed. | No monthly payment reminder issue; run `owner dues` by hand. |
| `KingVacua/pre-push-audit` | money-watchdog (`.github/workflows/money-watchdog.yml`, `scripts/check_money_cycle.py`) | day 1 at 06:15 and 12:15 (after owner-dues) | One GitHub issue titled `Money cycle gap for <YYYY-MM>` with marker `money-watchdog:<month>` when a report, report JSON, mail body or owner dues issue is missing, the mail body lacks the ready-to-send header, subject, due or paid payment line, report attached line or cancel line, has an internal term, or the owner dues issue has the wrong title, assignee, customer list, customer count, total due or amount line; exits nonzero when any gap exists or an existing gap issue names the wrong month; updates the issue body and comments when gaps change; closes the open issue with a comment when the month is clean; it also checks every ledger file under `customers/<owner>-<repo>/payments/` for a real customer, the monthly price, month, date, shape and duplicate months, and requires a paid month to have its dues and summary facts, so a corrupt or misplaced ledger file is a gap; checks every month named in an arrears line has a customer report and no ledger record, and that each arrears total equals the count times the monthly price, so a mismatch is a finding and an unpaid month is not a gap; checks every cancel file for a real customer, valid shape, valid month and date, and a stop month not before the first recorded month, and flags a corrupt or misplaced cancel file and any month at or after the stop month that still lists the customer as owing or in the dues issue, while earlier months still may; no commit. | A silent money cycle miss goes unnoticed; run `money watchdog` by hand. |
| `KingVacua/pre-push-audit` | money-summary (`.github/workflows/money-summary.yml`, `scripts/money_summary.py`) | day 1 at 13:45 (after money-watchdog) | One GitHub issue titled `Money summary for <YYYY-MM>` with marker `money-summary:<month>` with the customer count, price from `MONTHLY_PRICE`, total due, each customer's report, mail body and dues issue check result, and dues issue state; exits nonzero when any fact has a gap, including a wrong customer count, total due or arrears total in an issue body; adds a paid or unpaid line per customer for the month, the total collected and the total still due, then per-customer earlier unpaid months and total owed plus the total owed by everyone; an unpaid current customer and an earlier unpaid debt line are not gaps; earlier months count when before the reference month with a report and no payment, and the reference month is never late; a customer cancelled for that month or earlier is not counted; updates the issue body only when facts change; no second issue per month; no commit. | No monthly money summary; run `money summary` by hand. |
| `KingVacua/pre-push-audit` | schedule-reliability (`.github/workflows/schedule-reliability.yml`) | day 1 at 00:17 | Run summary only; no commit. | No monthly reliability table; the weekly report still shows the `## Schedules` section. |
| `KingVacua/pre-push-audit` | learn-causes (`.github/workflows/learn-causes.yml`) | day 2 at 06:23 | `reports/learned/{date}.md` in the run and run summary, with GitHub API quota failures listed separately from causes; no commit. | No monthly learned-causes report; new failure groups are not listed. |
| `KingVacua/pre-push-audit` | uptime (`.github/workflows/heartbeat.yml`) | every 15 min at :02, :17, :32, :47 | `status/health-report.json` (committed). | Combined report stays old; each repo still self-heals. |
| `KingVacua/pre-push-audit` | self-check (`.github/workflows/self-check.yml`) | every 15 min at :09, :24, :39, :54 | `status/health.json` and `status/heal.json` (committed); heals this repo's own workflows. | No self-heal; P26 reports stale after 2 periods; weekly report lists late. |
| `KingVacua/pre-push-audit` | live breaks (`.github/workflows/live-breaks.yml`, `scripts/find_live_breaks.py`) | every 30 min at :04, :34 UTC (22:04, 22:34 America/Chicago) | One GitHub issue per repo with a live failed run on the main head, titled `Live break: <owner>/<repo> <workflow name>` with marker `live-break:<owner>/<repo>`; skips GitHub API rate-limit (quota) failures with one plain line; adds one comment and closes it when the repo's main head is green; no commit. | Live breaks are not reported and open live-break issues stay open; run `live breaks` by hand. |
| `KingVacua/pre-push-audit` | keepalive (inside `.github/workflows/self-check.yml`) | last day of month at 22:07 | `.github/keepalive.md` (committed). | GitHub can disable the schedule after 60 days without activity. |
| `KingVacua/pre-push-audit` | weekly-audit (`.github/workflows/weekly-audit.yml`) | Monday at 03:11 | Run reports and `status/contract-state.json` in the run; updates one issue named `Weekly workflow audit`. | Weekly issue and reports stay old; open needs are not refreshed. |
| `KingVacua/Orca` | Apollyon heartbeat (heartbeat.yml) | every 6 hours at 00:13, 06:13, 12:13, 18:13 | Orca's status/heartbeat.json (committed). | Snapshot stays old; self-check dispatches after 2 missed periods. |
| `KingVacua/Orca` | self-check (self-check.yml) | every 15 min at :09, :24, :39, :54 | `status/health.json` and `status/heal.json` (committed); heals Orca's own workflows. | No self-heal; P26 reports stale after 2 periods; weekly report lists late. |
| `KingVacua/Orca` | keepalive (inside self-check.yml) | last day of month at 22:07 | `.github/keepalive.md` (committed). | GitHub can disable the schedule after 60 days without activity. |
| `KingVacua/Stocks-Financial` | self-check (self-check.yml) | every 15 min at :09, :24, :39, :54 | `status/health.json` and `status/heal.json` (committed); heals its own workflows. | No self-heal; P26 reports stale after 2 periods; weekly report lists late. |
| `KingVacua/Stocks-Financial` | keepalive (inside self-check.yml) | last day of month at 22:07 | `.github/keepalive.md` (committed). | GitHub can disable the schedule after 60 days without activity. |
| `KingVacua/VacuaInterval` | Apollyon read-only observer (apollyon-observer.yml) | every 6 hours at 00:57, 06:57, 12:57, 18:57 | `apollyon-output/` artifact. | Observation is missing; self-check dispatches after 2 missed periods. |
| `KingVacua/VacuaInterval` | Apollyon OPEN world writing batch (apollyon-world-work.yml) | daily at 23:57 | `apollyon-world-output/` artifact. | Batch output is missing; self-check dispatches after 2 missed periods. |
| `KingVacua/VacuaInterval` | BOOK-VACUA acceptance evidence (book-vacua-acceptance-evidence.yml) | every 6 hours at 00:23, 06:23, 12:23, 18:23 | Updates the dedicated acceptance evidence issue. | Evidence issue is not refreshed; self-check dispatches after 2 missed periods. |
| `KingVacua/VacuaInterval` | BOOK-VACUA adaptive operations (book-vacua-adaptive.yml) | every hour at :07, :27, :37, :52 | `adaptive-output/` artifact. | Adaptive baseline and status are not refreshed; self-check dispatches after 2 missed periods. |
| `KingVacua/VacuaInterval` | BOOK-VACUA visual asset audit (book-vacua-visual-assets.yml) | at 03:22, 09:22, 15:22, 21:22 | `visual-audit-report.json` in the run and run summary. | Visual audit is missing; self-check dispatches after 2 missed periods. |
| `KingVacua/VacuaInterval` | CI incident reporting (ci-response-events.yml) | every 15 min at :03, :18, :33, :48 | `response-output/` artifact and incident reports. Gated by `vars.CI_POLLING_ENABLED`. | No incident reports; skipped by design while the gate is off. |
| `KingVacua/VacuaInterval` | Database hygiene audit (database-hygiene-audit.yml) | daily at 21:57 | `inventory.json` and `plan.json` artifacts. Gated by `vars.DB_HYGIENE_AUDIT_ENABLED`. | No inventory or plan; skipped by design while the gate is off. |
| `KingVacua/VacuaInterval` | Read-Write Governance Observer (read-write-governance-observer.yml) | every 30 min at :12, :42 | Run summary only. | No governance observation; self-check dispatches after 2 missed periods. |
| `KingVacua/VacuaInterval` | self-check (self-check.yml) | every 15 min at :09, :24, :39, :54 | `status/health.json` and `status/heal.json` (committed); heals its own workflows. | No self-heal; P26 reports stale after 2 periods; weekly report lists late. |
| `KingVacua/VacuaInterval` | keepalive (inside self-check.yml) | last day of month at 22:08 | `.github/keepalive.md` (committed). | GitHub can disable the schedule after 60 days without activity. |
| `KingVacua/VacuaInterval-Canon` | self-check (self-check.yml) | every 15 min at :09, :24, :39, :54 | `status/health.json` and `status/heal.json` (committed); heals its own workflows. | No self-heal; P26 reports stale after 2 periods; weekly report lists late. |
| `KingVacua/VacuaInterval-Canon` | keepalive (inside self-check.yml) | last day of month at 22:07 | `.github/keepalive.md` (committed). | GitHub can disable the schedule after 60 days without activity. |
| `KingVacua/automations` | complexity (complexity.yml) | Monday at 00:40 | `reports/complexity.md` artifact; opens a trigger issue where a repo grew past a limit. | Complexity report and issue are not refreshed; self-check dispatches after 2 missed periods. |
| `KingVacua/automations` | schedule check (scheduled-job.yml) | every hour at :07 | Updates the failure issue. | Hourly failure check is missing; self-check dispatches after 2 missed periods. |
| `KingVacua/automations` | schedule digest (scheduled-job.yml) | daily at 01:20 | `reports/digest.md` artifact. | Digest is missing; self-check dispatches after 2 missed periods. |
| `KingVacua/automations` | self-check (self-check.yml) | every 15 min at :09, :24, :39, :54 | `status/health.json` and `status/heal.json` (committed); heals its own workflows. | No self-heal; P26 reports stale after 2 periods; weekly report lists late. |
| `KingVacua/automations` | keepalive (inside self-check.yml) | last day of month at 22:08 | `.github/keepalive.md` (committed). | GitHub can disable the schedule after 60 days without activity. |
| `KingVacua/vacua-bridge` | self-check (self-check.yml) | every 15 min at :09, :24, :39, :54 | `status/health.json` and `status/heal.json` (committed); heals its own workflows. | No self-heal; P26 reports stale after 2 periods; weekly report lists late. |
| `KingVacua/vacua-bridge` | keepalive (inside self-check.yml) | last day of month at 22:07 | `.github/keepalive.md` (committed). | GitHub can disable the schedule after 60 days without activity. |

## The maintenance window

The maintenance window is 02:00-03:00 America/Chicago every day. It is a local clock time, so it stays 02:00-03:00 in winter and summer. In UTC it is 08:00-09:00 in winter (CST) and 07:00-08:00 in summer (CDT).

During the window, each repo's self-check does not re-run, enable or dispatch workflows. It writes `status/health.json` with `maintenance: true` and a `skipped` line that says `maintenance window: status only`, then stops. The uptime heartbeat still runs and writes `status/health-report.json` with `maintenance: true`.

How a person knows it is active:

- The local clock is between 02:00 and 03:00 America/Chicago.
- `status/health.json` has `"maintenance": true` and `window_local` `"02:00-03:00"`.
- `status/health-report.json` has `"maintenance": true`.
- A self-check run summary says `inside, status only`.

## The status files

### `status/health.json`

This is one repo's self-check report. The top level has:

| Field | Plain meaning | A bad value looks like |
| --- | --- | --- |
| `schema_version` | File format number; always 1. | `2`, `"1"`, or missing. |
| `repo` | The repo this file belongs to, `owner/name`. | Another repo name or missing. |
| `changed_at` | UTC time of the last write. | A local time, no `Z`, or an old date. |
| `maintenance` | `true` inside 02:00-03:00 America/Chicago; else `false`. | `"false"` as text or missing. |
| `window_local` | Local window, `02:00-03:00`. | A different window. |
| `window_tz` | Time zone, `America/Chicago`. | `UTC` or another zone. |
| `window_utc` | UTC range for that day, for example `08:00-09:00 UTC`. | The summer range in winter. |
| `repos` | List with one object for this repo. | An empty list or more than one repo. |

The one object in `repos` has:

| Field | Plain meaning | A bad value looks like |
| --- | --- | --- |
| `repo` | The same repo name. | A different name. |
| `newest` | Newest run on `main`: `workflow`, `sha`, `conclusion`, `started_at`; `null` when there is no run. | Missing keys, a `sha` that is not 7 characters, or a time that is not UTC. |
| `late` | Scheduled workflows quiet for more than 2 periods or with no run: `workflow`, `file`, `last`, `reason`. | A missing list, an entry with no reason, or `last` in the future. |
| `failed` | Failed scheduled workflows: `workflow`, `run_id`, `conclusion`. | A missing list or a conclusion of `success`. |
| `healed` | Actions taken this run: `workflow`, `action` (`rerun`, `enable` or `dispatch`), optional `run_id`. | An action of `retry`, or a workflow not in `failed` or `late`. |
| `skipped` | Things not done: `workflow`, `reason` (for example API limit or maintenance window). | A missing list or an empty reason. |
| `checked_at` | UTC time of this check. | Missing, local time, or old. |
| `window_local`, `window_tz`, `window_utc`, `maintenance` | The same values as the top level. | Values that disagree with the top level. |

A missing or unreadable file shows as `missing` or `unreadable` in `status/health-report.json`.

### `status/heal.json`

This file stops the self-check from doing the same repair twice. It has two objects:

| Field | Plain meaning | A bad value looks like |
| --- | --- | --- |
| `dispatches` | Map of a dispatch or enable to its UTC time. Keys are `owner/repo|workflow name|YYYY-MM-DD`, `owner/repo|workflow file|enable`, or `heal|owner/repo|<workflow file>`. | A key for another repo, a time that is not UTC, or a value that is not a time string. |
| `reruns` | Map of a re-run request to its UTC time. Keys are `owner/repo|workflow name|run_id`. | A key with no run id or a time that is not UTC. |

Empty objects are normal. The file keeps the last 400 entries in each map. A missing `dispatches` or `reruns` object, or a time in the future, is bad.

### `status/ecosystem-report.md`

This is the weekly report for every repo in the contract. It has:

| Field | Plain meaning | A bad value looks like |
| --- | --- | --- |
| `Generated` | UTC time of the report. | Missing or an old date. |
| `Repositories` | Total, read and not read counts. | Counts that do not add up. |
| `## KingVacua/<repo>` | One section per repo. | A repo in the contract with no section. |
| `Newest main run` | Conclusion, short commit, time and workflow; or `none`. | `unknown` with no commit or time. |
| `Failed runs on main in the last 7 days` | Count and workflow names; or `0`. | A count that is not a number. |
| `API quota failures skipped on main in the last 7 days` | Separate count and workflow names for GitHub API rate-limit failures; or `0`. | A count that is not a number. |
| `P24 findings` / `P25 findings` | Counts from the checker. | A count that is not a number. |
| `Open Dependabot pull requests` | Count of open Dependabot pull requests. | A count that is not a number. |
| `Scheduled workflows running late` | `none`, a list of workflow names and times, or `not measured`. | `not measured` for every repo. |
| `Not read` | Why a repo could not be read. | An empty reason. |
| `## Schedules` | Worst ten workflows by reliability, with expected, actual, percent, gaps and verdict. | A workflow with no verdict or a missing total. |
| `## Customers` | One line per customer folder, or `No customer folders.` | A customer folder with no line or an empty line. |
| Customer errors | Folder name and reason for a bad customer folder. | A line with no folder name or no reason. |

`status/ecosystem-report.json` is the machine copy of the same report.

### `.github/keepalive.md`

This file is a monthly sign of life. It has a `# Keepalive` header, a short explanation, and one line per month:

`- YYYY-MM-DD monthly keepalive`

A bad value looks like a missing file, no header, a date that is not `YYYY-MM-DD`, a duplicate month, a line without `monthly keepalive`, or no new line for more than 60 days.

## Adding or removing a repo

### Add a repo

1. Add `owner/name` to `uptime/repos.txt`. This is the list the weekly audit clones.
2. Add the same name to `repos` in `contract/contract.json` with `role` and `needs`. Use the same needs as a repo of the same kind. Add `self-check` only if the repo has scheduled workflows.
3. If the repo has scheduled workflows:
   - Add it to `uptime/health-table.json` with its scheduled workflows and its `self_check` cron lines.
   - Copy `scripts/self_check.py` and `scripts/heal_missed_schedules.py` into `.github/self-check/`.
   - Render `.github/workflows/self-check.yml` from the template and commit it.
4. Add its scheduled workflows to `docs/OPERATIONS.md`.
5. Run these checks:
   - `python3 scripts/contract.py check`
   - `python3 scripts/check_all.py <checkout> --repo-name KingVacua/<repo> --skip-p26`
   - `python3 scripts/check_self_check_drift.py <checkout> --repo-name KingVacua/<repo> --canonical scripts/self_check.py --contract contract/contract.json`
   - `python3 scripts/check_workflow_state.py <checkout> --repo-name KingVacua/<repo>`
    - `python3 scripts/check_gate_tools.py <checkout> --repo-name KingVacua/<repo>`
  - `python3 scripts/check_workflow_yaml.py <checkout> --repo-name KingVacua/<repo>`
  - `python3 scripts/check_workflow_shell.py <checkout> --repo-name KingVacua/<repo>`
  - `python3 scripts/check_action_pin_agreement.py <checkout> --repo-name KingVacua/<repo>`
   - `python3 scripts/operations_check.py`
   - `python3 scripts/check_doc_commands.py . --repo-name KingVacua/<repo>`
   - `python3 scripts/knowledge_check.py`
6. Open one PR and merge only when every job passes.

### Remove a repo

1. Remove `owner/name` from `uptime/repos.txt`.
2. Remove the repo from `repos` in `contract/contract.json`.
3. Remove it from `uptime/health-table.json` if it is there.
4. Remove its scheduled rows from `docs/OPERATIONS.md`.
5. Run `python3 scripts/contract.py check` and `python3 scripts/operations_check.py`; open one PR.

The one thing that breaks every time: the two repo lists drift. `uptime/repos.txt` and `contract/contract.json` must name the same repos. If you edit only one, `contract.py check` fails when `repos.txt` has a repo the contract does not know, or the weekly audit skips a repo that is in the contract but not in `repos.txt`.

## What he should never do

- Never force-push `main`.
- Never edit a generated file by hand: `docs/RUNBOOK.md`, `status/health.json`, `status/heal.json`, `status/health-report.json`, `status/ecosystem-report.md`, `status/ecosystem-report.json`, `.github/keepalive.md`, or a rendered `.github/workflows/self-check.yml`. Change the source and let the workflow write it.
- Never change a workflow on `main` without a pull request.
- Never turn off a check to make a red run green. Fix the cause or record it in `plans/knowledge/ci-causes.md`.

## Schedule reliability

- `reliable` means 90 percent or more of expected runs happened; `late` means 50 to 90 percent; `dropped` means below 50 percent; `no data` means no runs or fewer than 3 expected runs.
- A `dropped` workflow needs a hand dispatch first, then a check of its cron line and permissions.
- If it drops again after that, consider an outside timer.

## Gate tool checks

- Run `python3 scripts/check_gate_tools.py <repo-root> --repo-name KingVacua/<repo>` after a workflow or gate change, or use `--clones clones` against the contract checkouts. P41 fails a step that runs `pytest`, `ruff`, a Python script that imports `pytest` or `hooks/pre-push-audit.sh` with pytest-importing root tests when no earlier step in the same job installs that tool on an Ubuntu runner image that does not ship it. It also fails a Python script that catches an import error and falls back to another test runner such as `unittest` instead of failing loud with a line naming the missing tool.
- P41 skips unclear cases: composite or unknown actions, literal `if: false` jobs and steps, non-Ubuntu or dynamic runners, runner-shipped tools such as `python3` and `unittest`, dynamic or unreadable installs, and missing or unparsable scripts. Each finding names the file, line, tool, exact reason and K-3.
- The nightly `workflow checker` runs P41 on this repository in its own step and on every contract checkout through `scripts/check_all.py`. The full list is in `README.md`.
- Run `python3 scripts/check_site_payload.py` after changing the site service-request payload, the intake fields or `config/site_payload.json`. It validates every contract against its pinned fixture header and body, then compares the fixture payload keys with the intake field constants named in the manifest. Use `--contract <name>` for one contract, `--site-file <site-checkout>/app/intake.py` for a site checkout, or `--live` to fetch the public `KingVacua/vacua-site` `app/intake.py` at `main` and fail on a stale fixture or live payload mismatch. It prints one plain match line per contract, or one plain line per missing or extra key, and exits nonzero on a mismatch or stale fixture. The workflow checker runs the fixture check on every push; `.github/workflows/site-payload-drift.yml` runs the live check daily, on each push to `main`, and by hand, and is separate from the blocking audit. The live workflow runs `scripts/site_payload_drift_issue.py` to open or update one issue assigned to KingVacua titled `Site payload drift found (YYYY-MM-DD)` with marker `site-payload-drift`, comments only when the facts change, and on a passing run comments on and closes the open issue; a push run on a fixture refresh commit passes and opens no issue. The check job has `contents: read`; only the issue job has `issues: write` and uses this repository's own `GITHUB_TOKEN`. Refresh steps are in `docs/SERVICE-RUNBOOK.md`.
- Run `python3 scripts/check_doc_commands.py . --repo-name KingVacua/pre-push-audit` after a doc change, or use `--clones clones` against the contract checkouts. P42 checks that `README.md`, `docs/OPERATIONS.md` and `docs/SERVICE-RUNBOOK.md` name only scripts, flags, paths, workflows and repositories that exist; placeholder examples check only script names and flags; output paths and run artifacts are skipped; findings name the doc file, line, missing item and reason. With `--clones`, it prints one line per checkout with the finding count and exits nonzero when any checkout has a finding.

## Workflow YAML and shell checks

- Run `python3 scripts/check_workflow_yaml.py <repo-root> --repo-name KingVacua/<repo>` after changing a workflow file, or use `--clones clones` against the contract checkouts. P43 fails a line at column 1 that is not a `key:` pair, a comment, a blank line or a YAML document marker, and fails a workflow with no `on:` trigger or no non-empty `jobs:` mapping. Each finding names the file, line and K-28. Flow-style root documents are skipped.
- Run `python3 scripts/check_workflow_shell.py <repo-root> --repo-name KingVacua/<repo>` after changing a step that runs in a container or with `shell: sh`. P44 fails a step that runs under `sh` and uses the bash-only `pipefail` option with `set`; put `shell: bash` on the step or job, or remove pipefail. Comments, echoes, bash steps and steps without pipefail pass. Each finding names the file, line, job, step and K-29.
- The nightly `workflow checker` runs P42, P43 and P44 on this repository in their own steps and on every contract checkout through `scripts/check_all.py`. The full list is in `README.md`.
- Run `python3 scripts/check_workflow_git.py <repo-root> --repo-name KingVacua/<repo>` after changing a workflow step that commits, rebases or pushes, or use `--clones clones` against the contract checkouts. P45 fails a push in this repo or a `self-check.yml` that does not set the local auth header before the first push and unset it after the last push, or that uses `GIT_CONFIG_*` env for the push; fails a `git commit` without `git add` earlier in the same step; and fails `git commit`, `git rebase` or `git pull --rebase` without all four identity env keys or local `git config user.name` and `user.email` earlier in the step. Findings name the file, line, job, step and K-35, K-36 or K-37.
- Run `python3 scripts/check_self_check_guard.py <repo-root> --repo-name KingVacua/<repo>` after changing a self-check workflow, script or test, or use `--clones clones` against the contract checkouts. P46 fails a `self_check.py` copy that dispatches with a display `name`, a missing display-name regression test in this repo, a missing local `.github/self-check/*.py` script named by `self-check.yml`, and a workflow that stages `status` with no folder creation step or script `os.makedirs(..., exist_ok=True)`. It skips a repository without `.github/workflows/self-check.yml` or `.github/self-check/self_check.py`, so an app script named `scripts/self_check.py` is not flagged (K-40). Findings name the file, line and K-34 or K-38.
- Run `python3 scripts/check_self_check_drift.py <repo-root> --canonical scripts/self_check.py --contract contract/contract.json --repo-name KingVacua/<repo>` after changing a self-check template or workflow. P22 skips a repository without `.github/workflows/self-check.yml`, `.github/self-check/self_check.py` or the contract `self-check` need, so an app-only `scripts/self_check.py` is not flagged (K-40); a checked repository still fails on a stale copy, missing heal script or workflow that does not render.
- Run `python3 scripts/check_vacuainterval_registry.py <repo-root> --repo-name KingVacua/VacuaInterval` after changing a workflow, registry or reviewed-writer list in VacuaInterval, or use `--clones clones` against the contract checkouts. P47 fails a workflow file with no registry card or a card naming a missing workflow, a card with invalid fields or tier, a `may_call` or `called_by` entry that disagrees with direct local reusable calls, a workflow with a write scope or `git push` whose card lists no writes, and reviewed `WRITERS` in `ops/hosted-gate/checks/faults.py` that does not equal the workflows with `contents: write` or `git push`. Findings name the file, line and K-32. Manual review remains for the meaning of each read/write tag, API or secret-backed writes not visible in the permissions block, and the tier choice.
- Run `python3 scripts/check_privileged_writers.py <repo-root> --repo-name KingVacua/VacuaInterval` after changing a privileged VacuaInterval writer or its registry card, or use `--clones clones` against the contract checkouts. P48 treats a workflow as a privileged writer when its registry writes include `environment-secret`, `branch` or a `main`/ref API write, or when its file contains a secret write or a GitHub API update to `main`. It fails unless the privileged write job runs only on `workflow_dispatch` (read-only `push`/`pull_request` jobs may remain only when every privileged job is gated by `if: github.event_name == 'workflow_dispatch'`), the registry tier is `owner-only`, and a plain review note in the registry card `note` or a `# Review note:` comment names what it writes and which token or secret it uses. When the declared permissions block is narrower than the recorded writes, the finding includes that block as evidence. Findings name the file, line, workflow and K-32.
- Run `python3 scripts/check_roles_bot.py <repo-root> --repo-name KingVacua/<repo>` after changing `roles.json` or Dependabot configuration, or use `--clones clones` against the contract checkouts. P49 requires a repository with `roles_check.py` and `.github/dependabot.yml` (or `.github/dependabot.yaml`) to list `dependabot[bot]` in `roles.json` with a role that grants `*`, so Dependabot workflow action-pin pull requests pass the role check; findings name the file, line and K-39.
- Run `python3 scripts/check_playwright_runner.py <repo-root> --repo-name KingVacua/<repo>` after changing a workflow that installs Playwright browsers, or use `--clones clones` against the contract checkouts. P50 fails a Playwright browser-install job on `ubuntu-latest` or another unpinned runner unless the workflow or repository pins Playwright 1.61.0 or later; jobs pinned to `ubuntu-24.04` and jobs without a Playwright browser install pass. Findings name the file, line, job, runner and K-46.
- Run `python3 scripts/check_dependabot_manifest.py <repo-root> --repo-name KingVacua/<repo>` after changing `.github/dependabot.yml` or the workflow files, or use `--clones clones` against the contract checkouts. P51 fails a repository whose `.github/dependabot.yml` (or `.yaml`) enables the `github-actions` ecosystem when it has no `.github/workflows/*.yml` or `*.yaml` file and no root action manifest (`action` file with a `.yml` or `.yaml` suffix), because Dependabot's updater then fails with `dependency_file_not_found`. Repositories with no Dependabot config or without `github-actions` pass. Findings name the repo, file, line and K-60.
- Run `python3 scripts/check_unittest_discover.py <repo-root> --repo-name KingVacua/<repo>` after changing a workflow that runs `python -m unittest discover` or `python3 -m unittest discover`, or use `--clones clones` against the contract checkouts. P52 checks the start directory that discover uses (`-s` when given, else `tests` when present). It fails when the test directory or a nested test subfolder lacks `__init__.py` and is not importable by that discover command. Repositories without unittest discover, pytest-only steps, directories with no test files and nested folders that are their own project (for example with `pyproject.toml`) pass. Findings name the repo, workflow file, line and missing `__init__.py` (K-58).
- Run `python3 scripts/check_workflow_paths.py <repo-root> --repo-name KingVacua/<repo>` after changing a workflow step that names a script or test file, or use `--clones clones` against the contract checkouts. P53 fails a `run:` command that names a missing repository path starting with `scripts/`, `tests/`, `tools/`, `projects/`, `game/`, `app/` or `hooks/`, or any missing token ending in `.py`, `.sh` or `.gd`. URLs, globs, variables, pattern option values, quoted heredoc bodies and generated temp files pass. Findings name the repo, workflow file, line, command and missing path (K-55).
- The nightly `workflow checker` runs P42, P43, P44, P45, P46, P47, P48, P49, P50, P51, P52 and P53 on this repository in their own steps and on every contract checkout through `scripts/check_all.py`. The full list is in `README.md`.
- `scripts/check_all.py` runs each rule behind a safe entry point. A missing or syntax-broken rule script, a rule crash, a timeout, garbage output, or a nonzero exit without a finding line becomes one plain finding naming the rule; other rules still run. Finding lines accept leading and trailing spaces, CRLF endings and any P rule name; `P1` inside a file name is not a finding. A normal run does not write to the checkout under test. `--scripts-dir DIR` runs rule scripts from DIR against temporary copies for tests. `--skip-p25` and `--skip-p26` skip only their rule; an unknown skip name exits 2 with one plain line. The nightly P1-P20 step wraps the checker in `timeout` (600 seconds by default), normalizes finding lines, and prints the P1-P20 `did not run` finding when the checker fails without a finding line. The proof tests and risk table are in `docs/audits/check-runner-hardening.md`.
- Guard break audit: `reports/guard-breaks-2026-12-17.md` lists one row per numbered rule and wired checker with the break test and the damage it simulates; it records the P30 missing-service-runbook fix. Run `python3 -m unittest tests.test_guard_breaks -q`; it fails when a `README.md` P rule or a script wired into `scripts/check_all.py` or `.github/workflows/check-workflows.yml` has no passing break row or its named test is missing.

## Payment ledger

- Each real customer folder may hold `customers/<owner>-<repo>/payments/<YYYY-MM>.json` with `schema_version` 1, `customer`, `month`, `amount` as a two-decimal dollar string such as `19.77`, `date` as `YYYY-MM-DD`, and a free-text `note`. `EXAMPLE-` folders and dotfiles are skipped, and the ledger has no field for a card number, a bank number or any other payment credential.
- When a payment arrives, run `python3 scripts/record_payment.py --customer <folder> --month YYYY-MM --amount 19.77 --date YYYY-MM-DD --note "payment link reference"`. Add `--replace` to replace the same customer and month or `--dry-run` to check without writing. The script refuses an unknown or `EXAMPLE-` customer, a bad month or date, an amount that is not exactly the price in `MONTHLY_PRICE`, a missing field, a month before the customer start month, a date before the customer start date, a corrupt or invalid cancel record, a month at or after a cancelled customer stop month, and a duplicate unless `--replace` is given. It sends no mail, opens no issue and never charges money.
- `money_summary` adds a paid or unpaid line per customer for the month, the total collected and the total still due, then per-customer earlier unpaid months and total owed plus the total owed by everyone; an unpaid current customer and an earlier unpaid debt line are not gaps. `owner_dues` adds one short line per customer that owes from earlier months, naming those months and the total owed, while the price, amount due line and mail body stay unchanged. `check_money_cycle` checks every ledger file for shape, price, month, date, duplicates and placement, requires a paid month to have its dues and summary facts, checks every month named in an arrears line has a customer report and no ledger record, and checks each arrears total equals the count times the monthly price. A mismatch or corrupt or misplaced ledger file is a finding; an unpaid month is not a gap. `scripts/payment_ledger.py` holds the shared reader, shape rules and arrears helper.
- Arrears rule: a month counts as unpaid for an active real customer when it is before the reference month, the customer folder was active that month (its README `Start date` is that month or earlier), a non-empty `customers/<owner>-<repo>/reports/<YYYY-MM>.md` exists, and no valid ledger record exists for that customer and month. The reference month is never counted as late while its cycle is in progress. The total owed is the count of those months times the one `MONTHLY_PRICE` constant.

## Customer cancellation

- Each real customer folder may hold `customers/<owner>-<repo>/cancel.json` with shape `schema_version` 1, `customer` as the folder name, `month` as the stop month `YYYY-MM`, `date` as `YYYY-MM-DD`, and a plain `note`. `EXAMPLE-` folders and dotfiles are skipped, and the record has no field for a card number, a bank number or any other payment credential.
- To stop service for a customer, run `python3 scripts/cancel_customer.py --customer <folder> --month YYYY-MM --date YYYY-MM-DD --note "reason"`. Add `--dry-run` to check without writing, or `--undo` to remove the cancellation and say so plainly. The script refuses an unknown customer, an `EXAMPLE-` folder, a bad month or date, a missing field, a date before the customer start date, a stop month before the customer's first recorded month, and an existing cancellation unless `--undo` is given. It writes one plain line naming the customer and stop month. It never deletes the customer folder, its reports, its payments or its issues, never sends mail, never touches another repo, and stores no card data.
- The cancellation applies to the stop month and later. A cancelled customer is not counted in `owner_dues`, `money_summary`, arrears or repeat unpaid reminders for the stop month and later; their earlier months still show what was owed or paid up to the month before the stop month. `customers_watch` writes no new reports from the stop month onward and keeps earlier reports. `check_money_cycle` checks that a cancel file belongs to a real customer, has the right shape and valid month and date, is not before the first recorded month, and that no month at or after the stop month lists that customer as owing or as a customer in the dues issue, while earlier months still may; a corrupt or misplaced cancel file is a finding.
- `scripts/customer_cancel.py` holds the shared cancel reader and validator; `scripts/cancel_rehearsal.py` runs the cancellation scenarios used by both rehearsals.

## Customer status

- To see where every customer stands, run `python3 scripts/customer_status.py --month YYYY-MM`; omit `--month` to use the current UTC month. It reads the same real customer folders, README start dates, reports, payment ledger and cancel files as the other money scripts through `owner_dues`, `money_summary`, `payment_ledger`, `customer_cancel` and `check_money_cycle`, skipping `EXAMPLE-` and dotfile folders in folder name order.
- Each plain block names the repository, folder, first month seen, last report committed, last month paid and amount, month now due and amount, and one standing line: `paid up`, `due this month`, `behind since <month>`, `cancelled from <month>`, or `not started` when no report exists yet. After the blocks the totals section lists the number of customers, active, cancelled, paid current month, amount collected this month, amount due this month, and total behind from earlier months; those totals agree with `money_summary` for the same month.
- Add `--json` for the same facts in a stable shape, or `--customer <folder>` to show one customer only; an unknown or `EXAMPLE-` folder is refused with a plain line. The script only reads and prints: it never writes a file, opens or edits an issue, sends mail, touches GitHub or stores card data. It exits nonzero with a plain line naming the file only on a broken or corrupt ledger, cancel file or unreadable folder. `--reports` keeps the older overdue-report view.

## Cause learner

- The monthly `learn-causes` workflow reads failing runs on main from the last 30 days, groups them by failing step and first error line, and writes `reports/learned/{date}.md` and the run summary. GitHub API quota failures are skipped from the cause groups and listed in a separate quota count. The weekly `red-runs` workflow runs `scripts/red_runs.py` on the 18 repos in `uptime/repos.txt`, drops current main-head, billing and quota runs, groups the rest and uploads its reports as an artifact; it never commits to main.
- `scripts/red_runs.py` validates inputs and arguments before writing. A missing, empty, unreadable, non-JSON or truncated required input or fixture file gives one plain `Error:` line and a nonzero exit; an optional `issues.json` that is missing, empty, corrupt or the wrong shape gives an explicit empty state. Wrong JSON shapes are skipped per item or repo so good runs and repos still appear. Runs with no valid id, no conclusion, still in progress, cancelled or skipped are out of scope; duplicate run ids are counted once after a valid run is accepted, and duplicate check names are read once. `--since` and `--until` accept a UTC date or ISO date-time; a bad date, reversed range, unknown flag, missing value, bad `--days` or overlong argument gives one plain `Error:` line and exits nonzero with no output file. A `Cause:` line with a missing, unknown or malformed K number, or a known pattern with no cause entry, is reported as an unknown cause and never dropped. The same failure text across several repos counts together in one shared top cause while groups stay per repo, workflow file, event and key line. Fixture mode uses the newest fixture run time, so two runs on the same input are byte-identical; `--until` pins a live report time, JSON keys are sorted, and warnings go to stderr when `--json` is used. Fixture mode writes only the requested output files, calls no network and reads no environment token. The audit is in `docs/audits/red-runs-hardening.md`.
- The shared classifier `scripts/quota_failure.py` (K-30) marks a failed job log as API quota only when its failure line matches a GitHub rate-limit message (HTTP 403 or 429 with a rate limit, secondary rate limit, or `API rate limit exceeded`). A test or build failure that mentions the API stays a real failure, and a log whose failure line lacks that message stays real. Malformed jobs, missing or non-text logs stay real failures. Duplicate failed job ids are read once, and duplicate job names with different ids are all checked before a run is marked quota. It calls no network, reads no environment token and writes no file. Live-break and repeat-failure detection skip quota runs with one plain line and open no issue; the weekly ecosystem report and learned-causes reports list them separately. Only a real token or a runner with its own quota removes the public API limit entirely.
- The learner never edits `plans/knowledge/ci-causes.md` by itself; it only marks each group `new`, `known` or `ambiguous` and writes a draft entry with all required fields only for a new group. A missing, empty or unreadable job log becomes a `Missing:` line and is not grouped. A group matching more than one K entry is listed as `ambiguous` with all matching ids and gets no draft. Malformed contract JSON exits 1 with one plain line. Report and summary writes refuse a path that resolves to the causes file.
- After it runs, a person reads the new groups, pastes the draft entry into `plans/knowledge/ci-causes.md`, and replaces the placeholder fields. Write `Guard: Pn` when a checker rule guards it, or keep `Guard: manual - <one-line reason>`.
- Run `python3 scripts/knowledge_check.py` after every change to `plans/knowledge/ci-causes.md` or `README.md`. It checks every K entry has Seen, Symptom, Cause, Evidence, Fixed by, Did not work, Prevention and Status (open or closed), with one plain finding for each missing or empty field, duplicate K number, numbering gap (K-5 and K-6 are reserved), invalid Guard or empty manual reason, duplicate P rule, malformed rule row, or P rule whose checker script is not wired into `scripts/check_all.py`. A malformed rule table is still a finding in `check_all.py`, while an absent README.md skips the rule table cleanly. `--write-report` never writes the report when any finding exists, writes nothing when the content is unchanged, and the report check reports stale files, extra sections or missing rows. The 2026-12-18 audit is in `docs/audits/knowledge-hardening.md`.
- Update `reports/no-automated-guard.md` with `python3 scripts/knowledge_check.py --write-report`. The report lists manual causes newest first, so the first entry is the next rule to build. K-3 is guarded by P41 (`scripts/check_gate_tools.py`), K-28 by P43 (`scripts/check_workflow_yaml.py`), K-29 by P44 (`scripts/check_workflow_shell.py`), K-32 by P47 (`scripts/check_vacuainterval_registry.py`) and P48 (`scripts/check_privileged_writers.py`), K-34 and K-38 by P46 (`scripts/check_self_check_guard.py`), and K-35, K-36 and K-37 by P45 (`scripts/check_workflow_git.py`); K-30 stays manual because only a real token or a runner with its own quota removes the public API limit, while `scripts/quota_failure.py` keeps quota failures out of live-break, repeat and cause reports; the 2026-12-17 discovery pass, with every failed main run and its cause, is in `reports/cause-discovery-2026-12-17.md`; K-39 is guarded by P49 (`scripts/check_roles_bot.py`), K-40 is guarded by P46 (`scripts/check_self_check_guard.py`) and P22 (`scripts/check_self_check_drift.py`), K-46 is guarded by P50 (`scripts/check_playwright_runner.py`), K-58 is guarded by P52 (`scripts/check_unittest_discover.py`), K-55 is guarded by P53 (`scripts/check_workflow_paths.py`), K-60 is guarded by P51 (`scripts/check_dependabot_manifest.py`), and the 2026-12-17 red-runs audit of failed and timed_out branch/event runs outside the main head is in `reports/red-runs-2026-12-17.md`.

## If it is quiet

When nothing has run for a day, look in this order:

1. Open the repo's Actions page and compare the newest run's head SHA with the newest commit on `main`. If they differ, the red run is old; there is nothing to fix.
2. Read `status/health.json` and `status/health-report.json`: check `late`, `failed`, `healed`, `skipped`, and `maintenance`. Read `status/heal.json` for recent dispatches and reruns.
3. Read the newest `workflow checker` run and `status/ecosystem-report.md` for stale schedules. If a workflow is stale, dispatch it by hand from Actions, then check its cron line and permissions.
