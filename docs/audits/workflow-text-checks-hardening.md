# Workflow text checks hardening audit

Adversarial audit of the workflow text validators:

- `scripts/check_workflow_commands.py` (P36)
- `scripts/check_workflow_shell.py` (P44)
- `scripts/check_workflow_git.py` (P45)

The shared workflow reader and helpers in `scripts/check_workflows.py` were
audited with them. The proof tests live in
`tests/test_workflow_text_hardening.py`. They run in temporary folders with
fake workflows, no network, no writes to the checkout under test and no real
repository data. Run them with:

`python3 -m unittest tests.test_workflow_text_hardening -v`

## Risks

| Risk | Status | What was found | What is in place now | Evidence |
| --- | --- | --- | --- | --- |
| 1. Hostile workflow YAML | fixed | The custom reader dropped tab-indented lines, skipped malformed indented entries and aliases as plain strings, mishandled escaped quotes before `#`, and turned `jobs: null`, a `jobs:` list, an empty file or a missing `jobs:` key into a silent pass. A file parsed only partly could still pass. | Single and double quoted scalars, backslashes, `$`, backticks, unicode and emoji, CRLF, tabs in run text, very long lines, empty step and job names, literal and folded block scalars and anchors/aliases are read or rejected with one plain finding line. Tab indentation, unknown aliases, malformed entries and flow roots fail closed. Empty or malformed `jobs:` and `steps:` shapes are findings instead of skips, so a partly parsed file never passes. | `test_hostile_yaml_variants_fail_without_traceback`, `test_empty_names_and_empty_jobs_shapes_fail_plainly`, `test_hostile_cli_prints_plain_finding_not_traceback` |
| 2. Symlinked, unreadable and oversized workflow files | fixed | A workflow file or `.github/workflows` folder symlinked outside the repository was followed. Invalid UTF-8 raised out of a checker, and there was no file size cap; one bad file could stop the others. | The shared scanner refuses a workflows folder or workflow file that resolves outside the repository before opening it. Reads are capped at 1 MiB, invalid UTF-8 and unreadable files give one plain finding naming the path, and each file is checked independently so other files still produce findings. | `test_symlinked_workflow_file_outside_repo_is_refused_other_file_checked`, `test_symlinked_workflows_folder_outside_repo_is_refused`, `test_unreadable_file_gives_one_plain_line_and_other_file_still_checked`, `test_file_over_size_cap_gives_one_plain_line_and_other_file_still_checked`, `test_invalid_utf8_file_gives_one_plain_line_and_other_file_still_checked` |
| 3. No false pass for each check | fixed | The git cleaner blanked a whole line beginning with `echo` or `printf`, so `echo "text"; git commit ...` skipped a real command. Hostile reader failures could skip a file entirely. | Negative tests assert P44, P36 and P45 fail on unsafe content, positive tests assert clean workflows pass, and per-file failures become plain findings. Echo and `printf` are blanked only for their own command segment, so a real command after `;` is still checked. | `test_shell_check_negative_unsafe_and_positive_clean`, `test_commands_check_negative_unsafe_and_positive_clean`, `test_git_check_negative_unsafe_and_positive_clean`, `test_echo_and_real_command_on_one_line_is_not_skipped` |
| 4. Sorted deterministic output | fixed | `check()` on P36 and P44 added the repository prefix twice, and a `--clones` run appended findings in clone order instead of globally sorted path then line order. | Findings are deduplicated and sorted by path, line, rule and message. Two runs with two `PYTHONHASHSEED` values produce byte-identical output, and all three CLIs sort findings globally across checked repositories. | `test_findings_sorted_and_hashseed_independent` |
| 5. Arguments and read-only runs | fixed | Stock `argparse` printed a usage dump and exited on unknown flags and missing values, and a fatal exception printed a Python traceback. | Unknown flags and missing values print one bounded plain `Error:` line to stderr, exit 2 (the documented convention used by `check_all.py` and the other command line tools), and print no usage dump. A sole `--help` or `-h` prints usage and exits 0. Successful and failing read-only runs write nothing to the checkout or working directory. | `test_unknown_flag_and_missing_value_give_one_plain_error_line`, `test_sole_help_flag_prints_usage`, `test_read_only_runs_write_nothing` |
| 6. Existing checks, tests and docs | checked | The new guards and messages could have broken `check_all.py`, the workflow checker job or existing tests and docs; `check_workflow_arguments.py` was read for the argument convention, but current main uses stock argparse there and the established plain `Error:` pattern is in `scripts/red_runs.py` and the customer tools. | Existing shell, commands, git, YAML and argument tests stay green; `tests/test_workflow_text_hardening.py` also asserts `check_all.py` still reports P36, P44 and P45. README, operations and service runbook notes describe the hardened file and argument behavior; no other workflows were changed. | `test_check_all_still_includes_all_three_rules`, full unittest run, `check_all.py`, workflow checker |
