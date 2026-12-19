# Rehearsal scripts hardening audit

Adversarial audit of the temporary-folder customer lifecycle rehearsals:

- `scripts/customer_rehearsal.py`
- `scripts/lifecycle_rehearsal.py`
- `scripts/month_rehearsal.py`
- `scripts/intake_rehearsal.py`
- `scripts/cancel_rehearsal.py` (shared cancellation scenarios)
- `scripts/cancel_customer.py` (called by the rehearsals and by people)

Plain Python 3, standard library only. Shared input checks, temp-target checks,
step timeout, store validation, redaction and cleanup live in
`scripts/rehearsal_safety.py` and reuse `scripts/report_safety.py`. Tests use
temporary folders, copied checkouts and fake clients only; no test uses the
network. Run the focused proof tests with:

`python3 -m unittest tests.test_rehearsal_hardening -v`

## Findings fixed

The rehearsals used stock `argparse` (usage dump, exit 2), read the host clock
when a month or date was absent, created their temp folder before checking
input paths, had no step timeout, did not check the customer store after each
step, and printed raw exception text that could leak tokens or private paths.
The scripts and helpers imported sibling modules without disabling bytecode,
which could create `scripts/__pycache__` in the repository. `cancel_customer`
returned exit 2 for usage errors and printed unredacted messages. Each
rehearsal now requires its date or month explicitly, validates arguments,
input paths and temp targets before creating anything, runs each child step
with an explicit timeout, validates the store after every successful child
step, cleans its temp folder on pass and fail, and prints one redacted plain
`Error:` line on failure. `check_all` passes a fixed date to the offline intake
rehearsal. No money rule, price, customer wording or workflow was changed, and
no check was weakened.

## Risks

| Risk | File | Fix | Test name | Result |
| --- | --- | --- | --- | --- |
| 1. Missing, empty, unknown or wrong-type flags | `scripts/customer_rehearsal.py`, `scripts/month_rehearsal.py`, `scripts/lifecycle_rehearsal.py`, `scripts/intake_rehearsal.py` | Use `report_safety.PlainArgumentParser`, require `--month` or `--date`, reject empty values, and print one `Error:` line with exit 1; no temp folder is created. | `test_bad_flags_fail_plain_and_create_nothing` | pass |
| 1. Bad arguments and redaction in `cancel_customer` | `scripts/cancel_customer.py` | Usage errors exit 1 with one plain redacted `Error:` line instead of exit 2. | `test_cancel_customer_bad_args_are_plain_exit_one_and_redacted` | pass |
| 1. Missing, folder, repo or symlink input path | `scripts/intake_rehearsal.py`, `scripts/lifecycle_rehearsal.py`, `scripts/rehearsal_safety.py` | Validate `--site-file` and `--intake-file` as regular, non-symlink, UTF-8 files before creating the temp folder; bad input prints one `Error:` line, exit 1 and creates nothing. | `test_bad_input_paths_fail_plain_before_creating_temp` | pass |
| 1. Temp target is the repo, a symlink, non-empty or outside temp | `scripts/rehearsal_safety.py`, all four rehearsal scripts | Validate the temp target (new `--temp-dir` or the random folder) before any write; refuse repo paths, symlinks, non-empty folders and paths outside the system temp root, and clean up only safe temp folders. | `test_bad_temp_targets_fail_plain_and_change_nothing`, `test_temp_target_helper_refuses_repo_symlink_nonempty_and_outside` | pass |
| 2. Missing, corrupt, read-only or mid-run changed store file | `scripts/rehearsal_safety.py`, `scripts/customer_rehearsal.py`, `scripts/month_rehearsal.py`, `scripts/lifecycle_rehearsal.py`, `scripts/intake_rehearsal.py` | After every successful child step, validate `index.json` plus each listed folder's `README.md` and `state.txt`, reject symlinks, read-only files, missing folders and index/state mismatches, and fail at the named step with cleanup. | `test_missing_corrupt_or_changed_store_fails_at_the_step_and_cleans`, `test_read_only_store_fails_at_the_writing_step_and_cleans` | pass |
| 2. Child exits non-zero without output | `scripts/rehearsal_safety.py`, rehearsal step checks | Reject non-zero exit codes with a named step message that says `no output`, exit 1, and remove the temp folder. | `test_child_nonzero_without_output_fails_and_cleans` | pass |
| 2. Child step times out | `scripts/rehearsal_safety.py`, `scripts/cancel_rehearsal.py`, all four rehearsal scripts | Run each child step with an explicit `step_timeout` (SIGALRM), raise `StepTimeout` with the step named, exit 1, and clean up the temp folder. | `test_child_timeout_fails_named_step_and_cleanup_runs` | pass |
| 2. Half-written result files and temp cleanup on pass and fail | `scripts/intake_rehearsal.py`, `scripts/rehearsal_safety.py`, all four rehearsal scripts | Write rehearsal request/JSON helper files atomically; clean the temp folder in `finally` on pass and fail; leave no temp folder or repo change after a failed run. | `test_only_temp_folder_changes_and_failures_clean_up`, `test_missing_corrupt_or_changed_store_fails_at_the_step_and_cleans` | pass |
| 3. Dates and months read from the host clock | `scripts/customer_rehearsal.py`, `scripts/month_rehearsal.py`, `scripts/lifecycle_rehearsal.py`, `scripts/intake_rehearsal.py`, `scripts/rehearsal_safety.py` | Remove `datetime.now` reads; require `--month` or `--date`; `current_month`, `_current_month` and `default_month` use only an explicit passed date or datetime; run fixed dates across month end and leap day with no clock access. | `test_clock_helpers_and_missing_dates_require_explicit_values`, `test_fixed_dates_across_month_end_and_leap_day_ignore_host_clock` | pass |
| 4. Writes outside the temp folder | All rehearsal scripts | Set `sys.dont_write_bytecode = True` before sibling imports so no `scripts/__pycache__` appears; make child imports and temp cleanup stay inside the temp folder; subprocess snapshots show the copied repo and temp root unchanged after pass and fail. | `test_only_temp_folder_changes_and_failures_clean_up` | pass |
| 4. Error lines leak tokens, home paths or secrets | `scripts/rehearsal_safety.py`, all rehearsal scripts, `scripts/cancel_customer.py` | Use `report_safety.reason_text` redaction for every failure reason and error line; test tokens, `/home/alice` paths and `token=` secrets are absent from stdout, stderr and the single `Error:` line. | `test_error_lines_redact_tokens_home_paths_and_secrets`, `test_cancel_customer_bad_args_are_plain_exit_one_and_redacted` | pass |
| 5. Non-deterministic output | All rehearsal scripts | Redact temp paths and host roots from errors; keep item ordering sorted; run each rehearsal twice with different `PYTHONHASHSEED` values and different temp roots and require byte-identical stdout and stderr. | `test_two_runs_are_byte_identical_across_hash_seeds_and_temp_roots` | pass |
| Existing checks and CI integration | `scripts/check_all.py`, `docs/SERVICE-RUNBOOK.md`, `plans/knowledge/ci-causes.md` | Pass the fixed date to the offline intake rehearsal in `check_all`, update runbook commands and default-month text, and add the K-70 cause and prevention rule. Existing focused rehearsal tests were updated only for the intentional exit-code and required-date contract. | `test_check_all_runs_intake_rehearsal_offline`, `test_intake_rehearsal`, `test_lifecycle_rehearsal`, `test_customer_rehearsal`, `test_month_rehearsal` | pass |
