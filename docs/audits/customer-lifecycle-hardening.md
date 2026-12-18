# Customer lifecycle hardening audit

Adversarial audit of the customer lifecycle command line tools:

- `scripts/cancel_customer.py`
- `scripts/customer_status.py`
- `scripts/customers_watch.py`

The shared ledger and payment files `scripts/payment_ledger.py` and
`scripts/record_payment.py` were read and checked with them. The proof tests
live in `tests/test_customer_lifecycle_hardening.py`. They run in temporary
folders with fake inputs and a fake scan client, with no network, no real
customer data, no mail and no payment. Run them with:

`python3 -m unittest tests.test_customer_lifecycle_hardening -v`

## Risks

| Risk | Status | What was found | What is in place now | Evidence |
| --- | --- | --- | --- | --- |
| 1. Unsafe customer folder names and symlinks outside `customers/` | fixed | Empty, `../escape`, `a/b`, `..`, unicode or spaces were not checked as names, and `..` was listed as a real customer, so cancel could target outside the folder. A symlink folder pointing outside was followed by status and watch, and cancel could write through it. CLI errors did not use a plain `Error:` line. | One shared name check accepts one plain ASCII folder name, and `owner_dues.list_customers` skips symlinks and unsafe names. Cancel refuses unsafe names and symlink folders before any path join or write. Status and watch skip unsafe and symlink entries, print one plain `Error:` line naming the folder, and still handle other customers. | `test_bad_customer_names_refused_without_listing_or_writes`, `test_symlink_outside_customers_is_not_followed` |
| 2. Bad ledger files and half-made customer folders stop other customers | fixed | Status raised on the first ledger finding, so one bad ledger hid every good customer. Watch ignored ledger findings and could write a report as if a broken customer were unpaid. A half-made folder without `README.md` still appeared in status, and a dangling ledger path was skipped without a finding. | Status and watch now report each ledger, cancel or folder problem on one plain `Error:` line naming the folder and keep working on the other customers. Bad-ledger customers are not written by watch, half-made folders are skipped, broken or symlinked ledger paths are findings, and payment paths that are directories or symlinks are findings. | `test_bad_ledgers_and_half_made_folders_do_not_stop_other_customers` |
| 3. Cancel rules and lifetime checks | fixed | Year `0000` was accepted by the month check, `customer_start_date` was missing from `customer_cancel` so a date before the start leaked a traceback, and a stop month before the first payment was not checked. Bad input errors did not use a plain `Error:` line. | `0000` is refused in every month check. Cancel refuses an unsafe name, symlink folder, unknown customer, duplicate cancellation, bad month or date, a month before the first recorded month or first payment, and a date before the customer start date with one plain `Error:` line and no change. A valid cancel keeps all earlier payment records unchanged, stores the documented stop month, and later months show no dues or new watch report. | `test_cancel_refusals_and_valid_cancel_lifecycle` |
| 4. Duplicate, corrupt, non-canonical and empty ledger months in status and totals | fixed | Duplicate month files, corrupt month files, non-canonical `19.770` or non-numeric amounts, and empty folders were handled inconsistently: status stopped at the first finding and did not show good months or totals. | Every bad month file is reported plainly with its folder, the duplicated or invalid month is never counted as paid, an empty customer folder is shown as `not started`, and good paid months still total in exact cents such as `$39.54` for two customers. Both text and JSON status views keep the same exact totals. | `test_status_bad_months_and_amounts_reported_good_totals_exact` |
| 5. Unknown flags, missing values, bad months or dates and very long values | fixed | `argparse` dumped usage text on unknown flags and missing values, month errors echoed the full value, and a very long note could be written. Status could print JSON or noisy errors for bad flags. | All three tools use a plain argument parser error that prints one `Error:` line and exits nonzero with no usage dump and no JSON on stdout. Bad `--month`, `--date` and `--today` values, year `0000`, and very long values are refused with one bounded `Error:` line. | `test_bad_flags_give_one_error_line_without_usage_or_json` |
| 6. Repeat runs, network use and write scope | checked | Status is read-only and deterministic, watch writes only its three report files under the target customer `reports/` folder, and cancel writes only the target `cancel.json`. | Repeated status text and JSON are byte-identical, repeated watch runs leave byte-identical reports and text, no network or mail call is made with the fake scan client, and the only changed paths are the documented report or cancel files inside the target customer folder. Shared ledger and payment scripts still write only under the temporary test tree. | `test_repeat_runs_identical_no_network_and_scoped_writes` |
