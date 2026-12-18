# Intake input hardening audit

Red-team audit of the public visitor fields that reach the self-run money path:
`name`, `email`, `repository`, `note` and `site_reference_id` from the site
service request form through `repository_dispatch` -> `customer-intake.yml` ->
`add_customer_from_request.py` -> folder names, `request.json`, state, reports
and the new-customer issue.

The proof tests live in `tests/test_intake_input_hardening.py`. They run in a
temporary folder with fake GitHub clients, no real mail, no real GitHub write
and no payment. Run them with:

`python3 -m unittest tests.test_intake_input_hardening -v`

## Input caps

| Field | Cap |
| --- | --- |
| `name` | 200 characters |
| `note` | 2000 characters |
| `email` | 254 characters, local part 64 characters |
| `site_reference_id` | 200 characters |
| `repository` owner and name | 100 characters each |

## Risks

| Risk | Status | What was found | What is in place now | Evidence |
| --- | --- | --- | --- | --- |
| 1. Path traversal in `repository` or `name` | fixed | `../x`, `./x`, `owner/..` and `owner/.` were accepted as repository values. A leading slash was normalized. `../../etc`, `..\..\etc`, drive letters and embedded slashes were already refused. `name` is not used in any path. | `.` and `..` repository parts are refused with one plain `Refused:` line. Leading slash still normalizes to the same customer folder. Folder, index, issue title, issue body folder and commit path all use the safe slug inside `customers/`. A traversal `name` creates no folder outside `customers/`. | `test_path_traversal_repository_and_name_stay_inside_customers`, `test_existing_mixed_case_folder_is_not_duplicated` |
| 2. Hostile text in `name`, `note` or `repository` | fixed | Newlines, HTML tags, Markdown links and backticks were cleaned in the issue body, but `@mentions` survived and `name` had no length cap. Repository values with newlines, backticks, `@`, HTML or quotes were already refused. | `plain_text` removes `@`, markup, HTML, backticks and newlines, and caps `name` and `note` in the rendered body. Issue title, report, mail body and commit message use the cleaned repository only. A hostile `name` or `note` cannot add a body line, break Markdown or ping a user. | `test_hostile_text_is_plain_capped_and_does_not_break_outputs` |
| 3. Email parsing | fixed | The old regex accepted commas, semicolons and malformed domains such as `a@b-.com`, `a@b..com`, `.a@example.com` and `a..b@example.com`. | `validate_email` refuses CR or LF before trimming, refuses comma and semicolon, checks domain labels and dots, and keeps odd valid addresses such as `User.Name+tag@Example.COM`, `o'hara@example.co.uk` and `first_last-1@sub.example-domain.org`. Refusals are one plain `Refused: email must be one plain address.` line with no folder or issue. | `test_email_parsing_accepts_odd_valid_and_refuses_header_injection` |
| 4. Case and URL forms for one repository | fixed | `Owner/Repo` and `owner/repo` produced different folders on a case-sensitive disk. `owner/repo.git`, trailing slash and query strings already cleaned to one value. | Repository values normalize to lowercase `owner/repo` for real customers, and an existing mixed-case folder in the index is found by casefold so no second folder is created. Query strings, trailing slash, `.git` and `github.com` URLs all resolve to one folder. Reserved `EXAMPLE-` folders keep their example name. | `test_case_and_url_forms_resolve_to_one_customer_folder`, `test_existing_mixed_case_folder_is_not_duplicated` |
| 5. Unicode and normalization | fixed | Accented and emoji values were refused as repository names. Customer names with accents or emoji were already safe because the folder comes from the repository slug. | Repository parts are folded with Unicode NFKD to safe ASCII, so `café/widgets` and its decomposed form `cafe\u0301/widgets` both become `cafe/widgets` and share one `cafe-widgets` folder; `acme/widget😀` becomes `acme/widget` and `acme-widget`. Customer names with accents or emoji share one safe folder and write a working first report. | `test_unicode_names_get_a_safe_folder_and_working_report` |
| 6. Very large inputs | fixed | `note` was capped at 2000 characters, but `name`, `site_reference_id` and repository parts had no cap. | All public fields are capped before any folder is made: `name` 200, `note` 2000, `email` 254, `site_reference_id` 200, repository part 100. Oversized input exits 2 with one plain `Refused:` line and creates no customer folder, so the workflow commit step cannot run. | `test_very_large_inputs_are_refused_before_any_folder_is_made` |
