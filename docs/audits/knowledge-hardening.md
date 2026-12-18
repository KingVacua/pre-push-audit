# Knowledge hardening audit

Adversarial audit of `scripts/knowledge_check.py` and `scripts/learn_causes.py`.
The proof tests live in `tests/test_knowledge_check.py` and
`tests/test_learn_causes.py`. Every test uses temporary files or fixture strings;
no test writes to the live knowledge file or outside its temporary folder.

Run them with:

`python3 -m unittest tests.test_knowledge_check tests.test_learn_causes -v`

## Risks

| Risk | Status | What was found | What is in place now | Evidence |
| --- | --- | --- | --- | --- |
| 1. Broken entry shape or numbering | fixed | Duplicate K numbers and numbering gaps were accepted. Empty Evidence or Prevention and bad Guard fields could pass with missing or multiple findings. | Duplicate K numbers and gaps are findings; reserved K-5/K-6 are declared in the causes preamble. Every shape failure gives one plain finding naming the K number and problem, exits 1, and prints no traceback. | `test_entry_shape_failures_are_one_plain_cli_finding` |
| 2. Report drift and report writes | fixed | Stale reports failed, but `--write-report` wrote the report even when findings existed and rewrote it on every run. | Stale reports, extra sections and missing rows fail. `--write-report` never writes when a finding exists, skips unchanged content, and refuses a path that resolves to the causes file. | `test_report_drift_is_reported_and_write_report_is_idempotent`, `test_write_report_never_writes_when_a_finding_exists` |
| 3. Rules table and wiring | fixed | Duplicate P ids were checked, but malformed rows were missed, `check_all.py` skipped P27 when a rules table could not be parsed, and a rule naming an unwired script could pass. | Malformed rows, duplicate ids and scripts not wired into `scripts/check_all.py` are findings. `check_all.py` reports a malformed table; an absent README.md still skips P27 cleanly. | `test_rule_file_failures_are_one_plain_finding_and_absent_rules_pass`, `test_check_all_reports_a_rules_table_that_cannot_be_parsed` |
| 4. Learner missing or unreadable logs | fixed | A missing or empty log became a fake `none` group; an unreadable log gave an unstructured error. | Missing, empty or unreadable logs become plain `Missing:` lines, are not grouped, never edit the knowledge file, and do not crash. | `test_missing_or_unreadable_log_gives_a_plain_missing_line` |
| 5. Learner unmatched and ambiguous groups | fixed | An unmatched group was already new; a group matching two K entries silently picked the first. | Unmatched groups stay `new` with a draft entry; two matching K entries are reported as `ambiguous` with both ids and no draft. The knowledge file is unchanged. | `test_unmatched_group_is_new_and_does_not_edit_the_knowledge_file`, `test_group_matching_two_k_entries_is_reported_ambiguous` |
| 6. Malformed contract JSON and knowledge-file writes | fixed | Malformed JSON exited with a line, but report or summary path collisions could overwrite the knowledge file. | Malformed JSON exits 1 with one plain line and no report. Report and summary paths that resolve to the causes file are refused in every path; tests confirm the bytes never change. | `test_malformed_input_json_gives_a_plain_line_and_writes_nothing`, `test_never_writes_the_knowledge_file_even_when_paths_collide` |
| 7. Unicode and odd markdown | fixed | A UTF-8 BOM could hide the first K entry from both readers; a trailing-space heading and 100000-character line were untested. | BOM is stripped in both readers, CRLF and trailing-space headings parse, long lines do not crash, and a broken BOM entry still fails loudly. | `test_unicode_and_odd_markdown_are_not_missed`, `test_unicode_odd_markdown_is_not_silently_missed` |
| 8. Temporary-folder test isolation | pass | Tests already used temporary roots and fake clients; new tests add path-collision and no-write assertions. | No test writes outside its temporary folder or changes `plans/knowledge/ci-causes.md`. | Both test files use `tempfile.mkdtemp()` and compare knowledge-file bytes before and after. |
