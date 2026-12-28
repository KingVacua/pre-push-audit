# Scheduled audit hardening audit

Adversarial pass on the schedule health and schedule healing capability added
in K-158 to K-160:

- `scripts/schedule_health.py`
- `scripts/heal_missed_schedules.py` and its copy `.github/self-check/heal_missed_schedules.py`
- `contract/schedule-health-allow.json`
- `.github/workflows/schedule-health.yml`
- `.github/workflows/weekly-audit.yml`

The proof tests are in `tests/test_scheduled_audit_hardening.py`. They use
temporary folders, fake clients and fake API openers only, with a socket guard
that fails on any real network call. Run them with:

`python3 -m unittest tests.test_scheduled_audit_hardening -v`

## Attack list and results

Each attack was tried against the scripts and a copy of the shipped allow-list
before the fix. All attacks end in one plain refusal or skip line, with no
traceback, no dispatch when the facts are doubtful, and no healthy state when
the numbers are missing.

| # | Attack | What the attack showed before the fix | What changed | Proof test |
| --- | --- | --- | --- | --- |
| 1 | Malformed or empty allow-list facts file | Plain allow-list error line already; no crash, no hiding | Kept. Wrong-shape entries and non-string fields also refused | `test_malformed_and_empty_allowlist_are_plain_refusals` |
| 2 | Allow-list facts entry whose workflow no longer exists | Plain stale-entry refusal already | Kept | `test_allowlist_entry_for_missing_workflow_is_refused` |
| 3 | Allow-list facts file or entry with an unexpected extra field | Accepted in silence. An entry with an extra key could hide a STALE workflow | Refuses unknown top-level and entry fields by name; schema version must be 1 | `test_extra_allowlist_fields_are_refused_and_do_not_hide_workflow` |
| 4 | Heal state facts file malformed, empty or with an unknown field | Plain `Error:` line already; zero dispatch, state unchanged | Kept | `test_malformed_empty_or_extra_heal_state_is_refused` |
| 5 | Dispatch call answers 403, 422, 500 or times out | Plain `dispatch failed ... skipped.` line already; zero issue writes and no state write | Kept | `test_dispatch_500_and_timeout_are_plain_and_write_no_issue`; 403/422 in `test_heal_own_schedules.py` |
| 6 | Same workflow already has a queued or in-progress run | Plain skip line already; no dispatch | Kept | `test_skips_workflow_whose_newest_run_is_queued`, `test_skips_workflow_whose_newest_run_is_in_progress`, `test_skips_workflow_with_any_active_run_even_when_newest_is_completed` |
| 7 | Same healer run fires twice on the same facts | Second run skipped on cooldown or state lock; one dispatch only | Kept | `test_refuses_second_dispatch_inside_hour`, `test_shared_state_lock_is_non_blocking_and_released` |
| 8 | Workflow is deliberately paused or disabled (`# State: parked`) | Healer dispatched the parked workflow; schedule health reported STALE or NEVER RAN | Both skip a parked workflow with one plain line; schedule health makes no run API call for it and does not report it healthy or stale | `test_parked_workflow_is_skipped_and_not_dispatched` |
| 9 | Workflow has `on: schedule:` but no cron line | Schedule health silently excluded it (`0 scheduled workflows`). Healer silently excluded inline `schedule: []` | Schedule health prints one parse refusal naming `on.schedule has no cron lines`; healer prints one skip line for null and empty-list schedules | `test_workflow_with_schedule_trigger_but_no_cron_is_refused` |
| 10 | Allow-list entry has the wrong shape or an unknown key | Wrong shape refused already; unknown key accepted in silence and hid the workflow | Both refused with one plain allow-list error line | `test_malformed_and_empty_allowlist_are_plain_refusals`, `test_extra_allowlist_fields_are_refused_and_do_not_hide_workflow` |
| 11 | Clock skew: last run or first commit is in the future | Schedule health reported a future last run as OK (age clamped to 0) and a missing first commit as NEVER RAN. Healer skipped safely but the line said new workflow | Schedule health reports UNKNOWN with a future or missing date reason; healer says the newest run is unreadable or future | `test_future_run_timestamp_is_unknown_not_ok`, `test_missing_or_future_first_commit_date_is_unknown` |
| 12 | Workflow ran a few seconds under its expected gap | Schedule health said OK; own-repo healer printed skip; old healer mode skipped in silence | Old healer mode now prints one plain `inside expected gap ... skipped.` line and compares exact seconds | `test_old_heal_inside_gap_prints_one_skip_line` |
| 13 | Huge repository with many workflows | Healer dispatched all 40 stale workflows in one run (40 dispatches). Schedule health reported all 40 in 0.05s | Healer stops at 6 dispatches per run, prints one plain dispatch-limit skip line and counts the remaining workflows as skipped. Schedule health reports every workflow with no cap on discovery | `test_huge_workflow_set_stops_after_dispatch_limit`, `test_many_workflows_schedule_health_reports_all_without_crash` |

## Summary of fixes

- `schedule_health.py`: rejects unknown allow-list top-level and entry fields,
  checks field types, and checks schema version 1.
- `schedule_health.py`: skips `# State: parked` workflows with one plain line
  and does not count them as healthy or stale.
- `schedule_health.py`: reports `on: schedule:` with no cron as a parse refusal
  instead of silently dropping it.
- `schedule_health.py`: reports UNKNOWN when the expected gap is missing, a run
  timestamp is in the future, or the first commit date is missing or in the
  future. It never reports OK or NEVER RAN on those doubtful facts.
- `heal_missed_schedules.py` and its copy: skip `# State: parked`, refuse a
  null or inline-empty schedule with no cron, print the old-mode inside-gap
  skip line, use exact-second gap checks in old mode, say when a run timestamp
  is unreadable or in the future, and cap dispatches at 6 per run with one
  plain skip line.
- No existing check was weakened, the allow-list stayed empty, and no other
  workflow was changed.

## What still cannot be proven offline

- A real GitHub API response for 403, 422, 500 or a real socket timeout; tests
  use fakes and a socket guard.
- Real Actions scheduler cadence and real clock skew; tests use a fixed clock.
- A workflow disabled through the GitHub UI or API (`disabled_manually`,
  `disabled_inactivity`) is not visible in a tarball or run list. Only the
  repository's file state `# State: parked` can be proven offline.
  `self_check.py` still handles `disabled_inactivity` separately.
- A concurrent run across two different machines or a crashed runner that
  leaves a stale lock; the local lock and cooldown only cover one shared state
  path and one repository's concurrency group.
- A state write failure after a successful dispatch: the dispatch stands, but
  the next run cannot see the cooldown and could dispatch again.
- Real API latency, quota and timeouts for a real multi-hundred-workflow
  repository.
