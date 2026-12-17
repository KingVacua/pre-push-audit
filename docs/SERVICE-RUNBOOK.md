# Service runbook

Price: $19.77 a month for each repository.

Customer folder: `customers/<owner>-<repo>/`. Copy `customers/README.md` to
`customers/<owner>-<repo>/README.md` and fill it in.

- Onboard a customer: run `python3 scripts/add_customer_from_request.py --repository <owner>/<repo> --customers-dir customers && python3 scripts/first_report.py --repository <owner>/<repo> --customers-dir customers`, or run the `customer onboard` workflow with the repository address. When a new real customer folder is created, the workflow opens one GitHub issue for Jermont titled `New customer: <owner>/<repo>` with marker `new-customer:<folder>`, assigned to KingVacua, using the existing money or customer label when one exists. If the issue cannot be opened, the job fails with a plain line naming the repository and the API error after the folder commit.
- Service request intake: `.github/workflows/customer-intake.yml` runs on a `repository_dispatch` event of type `service-request` (or manually with `workflow_dispatch` and the same fields). It writes the request to a file, runs `scripts/add_customer_from_request.py --request`, runs `scripts/first_report.py`, prints the first report in the run summary, commits the customer folder, first report, index and state to `main`, and opens one GitHub issue for Jermont when a new real customer folder is created; the request payload is untrusted input and the existing script checks are the only gate. A repeat request for the same repository is a plain no-op; a refusal fails the job with the script's plain line, makes no commit and leaves no folder. It sends no mail, takes no payment and opens no PR. Firing the dispatch needs a token the site holds; that part is not done yet.
- New customer issue: `scripts/new_customer_issue.py` opens one issue assigned to KingVacua titled `New customer: <owner>/<repo>` with the exact marker `new-customer:<folder>`. The body names the customer repository, folder, `FIRST-REPORT.md` path, `$19.77 a month` from `MONTHLY_PRICE`, the one step to read the first report and send it with the payment link, and the line that recording a payment later clears the month. A repeat run leaves an open issue alone; a changed fact adds one comment; a closed issue leads to a new issue; `EXAMPLE-` folders open no issue; names and notes are made plain. It uses an existing money or customer label only, never creates a label, sends no mail, takes no payment and stores no card data.
- Customer onboarding rehearsal: run `python3 scripts/customer_rehearsal.py --month 2026-12` to dry-run a brand new customer from a public request to the first monthly report in a temporary folder with a fake GitHub client. It runs `add_customer_from_request`, `customer_trial`, `customer_scan`, `first_report`, `customer_dispatch`, `customers_watch`, `owner_dues`, `check_money_cycle`, `money_summary`, `record_payment`, and the payment ledger checks, covers an unpaid month and a paid month, an earlier two-month arrears line, a wrong arrears total in an issue body as a finding, a later-active customer that owes nothing before its start date, a customer cancelled after paying, one cancelled while owing an earlier month, one cancelled before the current month's dues run, a bad cancel file and an undo, checks each refusal, the `EXAMPLE-` skip, a compact date, an odd valid repository name, and idempotence, and prints `customer rehearsal passed for <month>`. Use `--keep` to leave the temporary folder and print its path; the folder is removed by default. The chosen month defaults to the next calendar month in UTC. It never touches the real `customers` folder, real customers, real issues, real mail or real money.
- Read before sending: open `customers/<owner>-<repo>/FIRST-REPORT.md` and check its state; when the state says `needs access`, do not send a report.
- Sending and payment stay with the owner: this service never sends mail and never takes money. Each new monthly report has a Payment line and a ready-to-send mail body at `customers/<owner>-<repo>/reports/<YYYY-MM>-mail.txt`; the owner sends the mail body, sends the payment link, and collects the $19.77 payment by hand. The monthly `owner dues` issue reminds the owner to collect.
- When a payment arrives: run `python3 scripts/record_payment.py --customer <folder> --month YYYY-MM --amount 19.77 --date YYYY-MM-DD --note "payment link reference"` to write `customers/<owner>-<repo>/payments/<YYYY-MM>.json` with the month, amount, date and free-text note; add `--replace` to replace that month or `--dry-run` to check without writing, and note that the ledger stores no card or bank data and sends no mail, issue or charge.
- When a customer cancels: run `python3 scripts/cancel_customer.py --customer <folder> --month YYYY-MM --date YYYY-MM-DD --note "reason"` (add `--dry-run` to check without writing, or `--undo` to remove the cancellation and say so plainly). It writes `customers/<owner>-<repo>/cancel.json` with `schema_version` 1, `customer`, `month` as `YYYY-MM` (the stop month), `date` as `YYYY-MM-DD` (compact dates are normalized), and a plain `note`. It refuses with one plain line and a nonzero exit for an unknown customer, an `EXAMPLE-` folder, a bad month or date, a missing field, a stop month before the customer's first recorded month, and an existing cancellation unless `--undo` is given. From the stop month onward that customer is not counted in `owner_dues`, `money_summary`, arrears or repeat unpaid reminders; earlier months still show what was owed or paid up to the month before the stop month. `customers_watch` writes no new reports from the stop month onward and keeps earlier reports. `check_money_cycle` checks that a cancel file belongs to a real customer, has the right shape and a valid month and date, is not before the first recorded month, and that no month at or after the stop month lists that customer as owing or as a customer in the dues issue, while earlier months still may; a corrupt or misplaced cancel file is a finding. It never deletes the customer folder, its reports, its payments or its issues, never sends mail, never touches another repo, and stores no card or bank data.

## Run from the GitHub app

- Run from the app: open Actions and choose `customer scan` for one repository or `customer monthly` for every customer; click Run workflow, fill the inputs when asked, and tap Run workflow.
- Monthly reports: open Actions and choose `customers watch` (`.github/workflows/customers-watch.yml`; it runs by hand and on day 1) or run `python3 scripts/customers_watch.py --customers-dir customers` to write only under `customers/<owner>-<repo>/reports/` (`<YYYY-MM>.md`, `.json`, and `-mail.txt`) for every customer folder except `EXAMPLE-`; read the one plain line, the Payment line, and the mail body before sending. A cancelled customer gets no new report from its stop month onward; earlier reports stay.
- Owner dues: open Actions and choose `owner dues` (`.github/workflows/owner-dues.yml`; it runs by hand and on day 1 at 07:45 UTC, after `customers watch`) or run `python3 scripts/owner_dues.py --customers-dir customers --repo KingVacua/pre-push-audit` to open one issue for the current month assigned to KingVacua. The issue lists each customer folder, the amount due from `MONTHLY_PRICE`, the total due, and the mail body path to send with the payment link. Each customer that owes from earlier months gets one short line naming those months and the total owed, plus the overall total owed; the price, amount due line and mail body stay unchanged. Earlier months count when they are before the reference month, the customer folder was active that month, a monthly report exists and no payment is recorded; the reference month is never counted as late. If a customer's mail body file is missing, the issue lists it under `Mail body missing: <path>`; write that mail body before you send mail. It fails with a clear line when a customer README price does not match `MONTHLY_PRICE`, an existing mail body lacks the amount line, customer repo name or payment-link line, or an existing open dues issue is missing a customer. A closed dues issue is not reused; a new open issue is opened. If an open issue already exists, it opens no second one. It sends no mail and takes no money.
- Money watchdog: open Actions and choose `money watchdog` (`.github/workflows/money-watchdog.yml`; it runs by hand and on day 1 at 12:15 UTC and 18:15 UTC, after `owner dues`) or run `python3 scripts/check_money_cycle.py --customers-dir customers --repo KingVacua/pre-push-audit` to check each real customer folder except `EXAMPLE-` for `customers/<owner>-<repo>/reports/<YYYY-MM>.md`, `.json` and `-mail.txt` (all must exist and be non-empty), to check the mail body holds the amount line for the month, the customer repository name and the payment-link line, and to check that an owner dues issue for the month exists, open or closed, found by its `owner-dues:<month>` marker, is assigned to KingVacua, has the expected title built from `MONTHLY_PRICE`, lists every real customer folder in its body, and has the right customer count, total due and amount line. It also checks every ledger file under `customers/<owner>-<repo>/payments/`: it belongs to a real customer, matches the monthly price and month, has a valid date and shape, and has no duplicate months; a month marked paid must have its dues and summary facts; every month named in an arrears line must have a customer report and no ledger record, and each arrears total must equal the count times the monthly price; a mismatch or corrupt or misplaced ledger file is a finding, while an unpaid month is not a gap. If something is missing, it opens one issue titled `Money cycle gap for <YYYY-MM>` with marker `money-watchdog:<month>` and one line per gap, and exits nonzero. It fails when an existing gap issue title or body names the wrong month. If that marker issue is open and the gap list changes, it updates the issue body and adds one short comment; if the gaps are the same, it does nothing. If the month is clean and that issue is open, it adds one short comment naming what was fixed and closes the issue. A closed issue is not reopened or commented on. It also checks every `customers/<owner>-<repo>/cancel.json`: it must belong to a real customer, have the right shape and a valid month and date, and not be before the customer's first recorded month; a corrupt or misplaced cancel file is a finding; no month at or after a customer's stop month may list that customer as owing or as a customer in the owner dues issue, while earlier months still may. It sends no mail and takes no money.
- Money summary: open Actions and choose `money summary` (`.github/workflows/money-summary.yml`; it runs by hand and on day 1 at 19:45 UTC, after the 18:15 UTC money watchdog re-check) or run `python3 scripts/money_summary.py --customers-dir customers --repo KingVacua/pre-push-audit` to write one issue titled `Money summary for <YYYY-MM>` with marker `money-summary:<month>`. The issue lists the number of real customer folders except `EXAMPLE-`, the price from `MONTHLY_PRICE`, the total due for the month, a paid or unpaid line per customer for the month, the total collected and the total still due, per-customer earlier unpaid months and total owed, the total owed from earlier months by everyone, and for each customer whether the report, mail body and owner dues issue checks pass or which item is missing, plus whether the dues issue is open or closed. Earlier months count when they are before the reference month, the customer folder was active that month, a customer report exists and no payment is recorded; the reference month is never counted as late. An unpaid current customer and an earlier unpaid debt line are not gaps. It exits nonzero when any fact has a gap, including a corrupt ledger, a wrong customer count, a wrong total due or a wrong arrears total in an issue body. If the issue already exists for the month, it updates the body only when the facts changed; otherwise it does nothing. It sends no mail, takes no money, and never edits the owner dues issue or any customer file.
- Live breaks: open Actions and choose `live breaks` (`.github/workflows/live-breaks.yml`; it runs every 30 minutes and by hand) and set `dry_run` to true for a read-only check, or run `python3 scripts/find_live_breaks.py --repos uptime/repos.txt --repo KingVacua/pre-push-audit --dry-run`. It reads the 18 public repositories from `uptime/repos.txt`, looks at the newest completed runs on `main`, and treats a failed run as live only when its head SHA equals the current head of `main`; an old failed run is skipped. It opens one issue titled `Live break: <owner>/<repo> <workflow name>` with marker `live-break:<owner>/<repo>`, naming the commit, run URL and failed jobs. Repeat runs add no duplicate. When the repo's newest run on the `main` head is green again, it adds one short comment and closes the issue; a closed issue reopens only for a new break. It uses this repository's own `GITHUB_TOKEN`, needs no new secret, only reads the other public repositories, and writes no repository files.
- Quota failures: the failed-run readers (`find_live_breaks.py`, `learn_causes.py`, `open_repeat_issues.py`, `ecosystem_report.py`) use `scripts/quota_failure.py` (K-30) to mark a job log as GitHub API quota only when its failure line matches 403 or 429 with a rate limit, a secondary rate limit, or `API rate limit exceeded`. A test or build failure that mentions the API stays a real failure, and an unreadable log stays real. Live-break and repeat-failure detection skip quota runs with one plain line; the weekly and learned-causes reports list them in a separate quota count. Only a real token or a runner with its own quota removes the public API limit entirely. Run `python3 -m unittest tests.test_quota_failures -q` to check the classifier.
- Monthly money cycle rehearsal: run `python3 scripts/month_rehearsal.py --month 2026-12` to dry-run the full day-1 cycle in a temporary folder with a fake GitHub client. It runs `customers_watch`, `owner_dues`, `record_payment`, `check_money_cycle` and `money_summary` for the chosen month and the next month, covers a paid customer, an unpaid current customer, a customer unpaid for two earlier months, a later-active customer that owes nothing before its folder start date, a wrong arrears total in an issue body as a finding, a customer cancelled after paying, one cancelled while owing an earlier month, one cancelled before the current month's dues run, a bad cancel file and an undo, checks that markers, issues and titles do not collide across the year rollover, and prints `rehearsal passed for <month>`. Use `--keep` to leave the temporary folder and print its path; the folder is removed by default. The chosen month defaults to the next calendar month in UTC. It never touches the real `customers` folder, real issues, real mail or real money.
- Gate tools: after a workflow or gate change, run `python3 scripts/check_gate_tools.py . --repo-name KingVacua/<repo>` or `python3 scripts/check_gate_tools.py . --repo-name KingVacua/pre-push-audit --clones clones` to check the contract checkouts. P41 fails a step that runs `pytest`, `ruff`, a Python script that imports `pytest` or the audit gate without an earlier install on a runner image that does not ship the tool, and fails a Python script that falls back to another runner on an import error. It skips unclear cases and names the file, line, tool and reason (K-3).
- Money self-break tests: run `python3 -m unittest tests.test_money_breaks -q` to run the real money scripts and both rehearsals as subprocesses in temporary folders against known bad and good inputs. Bad inputs must exit nonzero with a clear line and write nothing outside the temporary folder; good inputs must exit 0. The suite covers `customers_watch`, `owner_dues`, `check_money_cycle`, `money_summary`, `month_rehearsal` and `customer_rehearsal`, including paid and unpaid current months, a customer unpaid for two earlier months, a later-active customer that owes nothing before its start date, a wrong arrears total in an issue body as a finding, a customer cancelled after paying, one cancelled while owing an earlier month, one cancelled before the current month's dues run, a bad cancel file and an undo.
- Guard break audit: `reports/guard-breaks-2026-12-17.md` lists every P rule and wired checker with the break test and the damage it simulates, including the P30 missing-service-runbook fix. Run `python3 -m unittest tests.test_guard_breaks -q`; it fails when a numbered rule or a wired checker has no passing break row or its named test is gone.
- Doc command check: run `python3 scripts/check_doc_commands.py . --repo-name KingVacua/pre-push-audit` to check that `README.md`, `docs/OPERATIONS.md` and `docs/SERVICE-RUNBOOK.md` name only scripts, flags, paths, workflows and repositories that exist. Use `--clones clones` to check every contract checkout in that folder; it prints one line per checkout with the finding count and exits nonzero when any checkout has a finding. Placeholder examples in fenced blocks check only the script name and flags; output paths and run artifacts are skipped; findings name the doc file, line, missing item and reason.
- Workflow YAML: after a workflow change, run `python3 scripts/check_workflow_yaml.py . --repo-name KingVacua/<repo>` or add `--clones clones` to check the contract checkouts. P43 fails a stray column-1 line, a missing `on:` trigger or a missing non-empty `jobs:` mapping, and names the file, line and K-28.
- Workflow shells: after adding a container job or a step with `shell: sh`, run `python3 scripts/check_workflow_shell.py . --repo-name KingVacua/<repo>` or add `--clones clones`. P44 fails a `sh` step that uses `set` with the bash-only `pipefail` option; add `shell: bash` or remove pipefail. It names the file, line, job, step and K-29.
- Workflow git steps: after changing a step that commits, rebases or pushes, run `python3 scripts/check_workflow_git.py . --repo-name KingVacua/<repo>` or add `--clones clones`. P45 fails a push in this repo or a `self-check.yml` that does not set and unset the local auth header around the push or that uses `GIT_CONFIG_*` env, a `git commit` without `git add` earlier in the same step, and a commit or rebase without all four identity env keys or local `git config user.name` and `user.email`. It names the file, line, job, step and K-35, K-36 or K-37.
- Self-check guard: after changing a self-check workflow, script or test, run `python3 scripts/check_self_check_guard.py . --repo-name KingVacua/<repo>` or add `--clones clones`. P46 fails a dispatch target taken from the display name, a missing display-name regression test in this repo, a missing local self-check script named by `self-check.yml`, and a staged `status` folder with no folder creation step or script `os.makedirs(..., exist_ok=True)`. It names the file, line and K-34 or K-38.
- VacuaInterval registry guard: after changing a VacuaInterval workflow, registry or reviewed-writer list, run `python3 scripts/check_vacuainterval_registry.py . --repo-name KingVacua/VacuaInterval` or add `--clones clones`. P47 fails a missing or stale registry card, invalid card fields or tier, a `may_call` or `called_by` mismatch with direct local reusable calls, a write scope or `git push` with no recorded writes, and reviewed `WRITERS` that does not match workflows with `contents: write` or `git push`. It names the file, line and K-32; a person still reviews what each workflow truly reads and writes and its tier.
- Privileged writer guard: after changing an environment-secret, branch or main-API writer or its registry card, run `python3 scripts/check_privileged_writers.py . --repo-name KingVacua/VacuaInterval` or add `--clones clones`. P48 requires the privileged write job to run only on `workflow_dispatch` (read-only `push`/`pull_request` jobs are allowed only when every privileged job is dispatch-gated), the tier to be `owner-only`, and a plain review note naming what it writes and which token or secret it uses. It includes a narrower permissions block as evidence in the finding and names the file, line, workflow and K-32.
- Choices: `report-only` keeps the report as a run artifact and makes no commit; `report-and-commit` writes the report and customer README to `main`.
- Artifact: on `report-only`, open the finished run and download the `customer-report` artifact to send the report to the customer.

## 1. Day 0: a request arrives

- Run: open `https://github.com/<owner>/<repo>`.
- Check: the repository is public, has at least one `.yml` or `.yaml` file in
  `.github/workflows/`, and is not a fork of a bot-only repository.
- Reply: "Thanks. I checked `<owner>/<repo>`: it is public and has workflow
  files, so I can start. The service is $19.77 per month for this repository.
  I will send the first report on day 1. Reply yes and I will begin."
- Worked: the page says Public, shows a workflow file, and the repository is
  not a fork of a bot-only repository.
- If it fails: if the page says Private, has no workflow files, or is a fork
  of a bot-only repository, do not accept.

## 2. Day 1: the first scan

- Run:

  ```sh
  mkdir -p customers/<owner>-<repo>/reports
  cp customers/README.md customers/<owner>-<repo>/README.md
  python3 scripts/customer_scan.py <owner>/<repo> --out-dir customers/<owner>-<repo>/reports
  ```

- Report lands in `customers/<owner>-<repo>/reports/<owner>-<repo>.md` and
  `customers/<owner>-<repo>/reports/<owner>-<repo>.json`.
- Fill `customers/<owner>-<repo>/README.md`: repository address, start date,
  price, day 1 findings, and set `Last monthly report` to the scan date.
- Send the customer the Markdown report and this line: "Read N workflow files.
  Found N findings. Worst level: X."
- Worked: the command prints the summary line and both report paths; the
  README has all fields.
- If it fails: if the command says `GitHub returned HTTP 404`, check the
  repository name and that the repository is public.

## 3. First fixes

- Run: open the workflow file on GitHub, click Edit, choose "Create a new
  branch for this commit and start a pull request". Use one branch and one
  pull request for one fix.
- Say in the pull request: "This pull request fixes `<finding>` in
  `.github/workflows/<file>.yml`. It changes no logic, no tests, and no
  wording. Please review and merge if it looks right."
- Never change without asking: their logic, their tests, or their wording.
- After the customer merges, add one line under `## Fixed` in
  `customers/<owner>-<repo>/README.md`: `- YYYY-MM-DD: <what changed>.`
- Worked: the pull request shows only workflow files changed, the checks pass,
  and the customer merges it.
- If it fails: if a check fails, read the failing line and check the pinned
  action version; do not change their code to make it pass.

## 4. Monthly report

- Run:

  ```sh
  python3 scripts/customer_scan.py <owner>/<repo> --out-dir customers/<owner>-<repo>/reports
  ```

- Update `Last monthly report` in `customers/<owner>-<repo>/README.md` to
  today's date.
- The monthly report has a `Payment:` line with the amount due and a note that
  the owner will send a payment link. Next to the report,
  `customers/<owner>-<repo>/reports/<YYYY-MM>-mail.txt` holds a ready-to-send
  mail body with the amount due and a note that the owner will follow up with
  a payment link. The workflow sends no mail and takes no money; send the mail
  body and collect the $19.77 payment by hand.
- Send the customer the Markdown report and this line: "This month's report:
  read N workflow files, found N findings, worst level X."
- Run `python3 scripts/customer_status.py --strict` once a month; it exits 1
  if any customer is overdue.
- Worked: the scan prints the summary and report paths; the status line shows
  the new report date and no `OVERDUE`.
- If it fails: if the scan says `GitHub returned HTTP 404`, check the
  repository name and that it is still public; if status says `OVERDUE`, send
  the report now.

## 5. When to stop

- Run: `python3 scripts/customer_status.py` or read the `## Customers` section
  of the weekly ecosystem report.
- Stop line: drop a customer when the repository is private or deleted, has no
  workflow files, or the customer asks to stop.
- Worked: the customer line shows a recent last report and no `OVERDUE`.
- If it fails: if the line says `OVERDUE` or the repository is private or
  deleted, stop and close the customer folder.
