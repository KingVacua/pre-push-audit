# Checker rules P11 to P19, run on all 18 repos

Date: 2026-12-14. Checker: `python3 scripts/check_all.py <repo> --repo-name KingVacua/<repo>`.
Every repo is a fresh clone of `origin/main` at the time of the scan.

## The rules and their tests

`tests/test_hardening_rules.py` holds 25 tests: 23 for the rules and 2 for
`check_all.py` itself.

| Rule | Tests | What it accepts, as well as what it rejects |
| --- | --- | --- |
| P11 permissions block on the workflow or on every job | 2 | permissions at the top, or on each job |
| P12 `timeout-minutes` on every job that has steps | 2 | no timeout on a `uses:` job |
| P13 `concurrency:` on the workflow; no `cancel-in-progress: true` on a job that writes | 5 | `cancel-in-progress: true` when no job writes; a `workflow_call`-only file |
| P14 `persist-credentials: false` on a checkout in a job that never pushes | 2 | a job that pushes keeps the token |
| P15 no secret on a command line, and none echoed | 4 | an env-only secret, and a guard line that prints a fixed string |
| P16 a secret guard names the secret it guards | 2 | a message that names the secret |
| P17 no two scheduled workflows on the same minute | 2 | two workflows on different minutes |
| P18 a repo with a `schedule:` has a keepalive | 2 | a keepalive file, or a scheduled job that commits |
| P19 a pinned `uses:` SHA carries the release in a comment | 2 | `@<sha>  # v4.2.2` |

Whole suite: `python3 -m unittest discover -s tests` runs 84 tests, all OK
(`test_check_workflows.py` 30 for P1 to P9, `test_hardening_rules.py` 25,
`test_check_hook_drift.py` 10 for P10, `test_uptime.py` 19).

The uptime tests that cover the window: `test_winter_day_gives_08_to_09_utc`,
`test_summer_day_gives_07_to_08_utc`, `test_inside_and_outside_in_both_seasons`,
`test_bad_window_is_loud`, `test_bad_time_zone_is_loud`,
`test_maintenance_window_writes_but_never_heals`.

Three shapes that would have been false findings, and why the rule is worded as it is:

- P13 skips a workflow whose only trigger is `workflow_call`. It runs inside the
  caller, so the caller's `concurrency:` applies; the four VacuaInterval
  reusable files take their concurrency from `book-vacua-coordinated-ci.yml`.
- P18 passes when a file or a workflow mentions keepalive, or when a scheduled
  job in the repo runs `git push`. Orca commits its own status file, so it keeps
  itself alive.
- P15 flags a secret only after an `echo` or `printf` on the same line. A guard
  line such as `[[ -n "${GH_TOKEN:-}" ]] || { echo '::error::GH_TOKEN is not set'; }`
  names the variable but prints a fixed string, so it is not an echo.

## Findings per repo

Scan of all 18 repos: 6 findings in 4 repos. 14 repos: 0 findings.

| Repo | Rule | Place | What |
| --- | --- | --- | --- |
| ApollyonCore | P15 | `ci.yml:87` | `printf 'header = ...%s' "$RENDER_API_KEY" \| curl --config -` put the key in `printf`'s argv. |
| VacuaInterval | P13 | `book-vacua-freshness-diagnostics.yml:4` | `cancel-in-progress: true` on a workflow whose `publish` job posts a PR comment. |
| VacuaInterval | P16 | `database-hygiene-audit.yml:40` | The guard names `INGRESS_TEST_DATABASE_URL` but not the secret it comes from, `DB_HYGIENE_AUDIT_DATABASE_URL`. |
| VacuaInterval | P18 | `apollyon-observer.yml:4` | A `schedule:` with no keepalive file. |
| automations | P18 | `scheduled-job.yml:9` | A `schedule:` whose job writes issue comments, not commits, so the repo stays quiet. |
| apollyon-core | P9 | `.github/workflows/` | No workflow file at all. |

## What was fixed

| Repo | PR | Change |
| --- | --- | --- |
| ApollyonCore | #7 | The header reaches `curl` through a here-document on stdin; the key is in no argument list. |
| VacuaInterval | #64 | `cancel-in-progress: false`; the guard message names `DB_HYGIENE_AUDIT_DATABASE_URL`; `.github/keepalive.md` added; `plans/knowledge/ci-causes.md` entry for P11 to P19. |
| automations | #6 | `.github/keepalive.md` added. |
| pre-push-audit | #13 | P11 to P19, `check_all.py`, the local window with `zoneinfo`, the weekly audit, the README rules table. |

Each PR was green on its own checks before the merge. Checker result on each
branch: 0 findings.

The keepalive files also arrive with the monthly job in `heartbeat.yml`, which
appends one dated line to `.github/keepalive.md` in every repo that has a
`schedule:`. The files were added early so the rule passes now, not on the 1st.

## What is left

| Repo | Rule | Why it is not fixed here |
| --- | --- | --- |
| apollyon-core | P9 | The repo has no `.github/workflows/` directory. A workflow needs a test command and a runner choice that only the owner can make; a guessed `ci.yml` would be a red check on main. |

After the four merges, the weekly audit reports 1 finding in 18 repos:
`apollyon-core` P9.

## Not touched

`my-device` and `vacua-inbox` data path filters: unchanged. Both repos report 0
findings, and no file in them was edited.

## One process note

`scripts/check_workflows.py` was not edited in this pass. Its P1 to P9 rules and
their 30 tests pass unchanged. P11 to P19 live in `scripts/hardening_rules.py`,
and `scripts/check_all.py` runs both sets. The nightly `check-workflows.yml` and
the weekly `weekly-audit.yml` call `check_all.py`, so every rule runs in both.
Future rules go in `hardening_rules.py` too.
