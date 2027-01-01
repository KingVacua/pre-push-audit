#!/usr/bin/env python3
"""Apply the P125 non-workflow edits once on the feature branch."""

from pathlib import Path


def replace(path, old, new, count=1):
    target = Path(path)
    text = target.read_text(encoding="utf-8")
    if old not in text:
        raise SystemExit("missing anchor in %s: %r" % (path, old[:80]))
    target.write_text(text.replace(old, new, count), encoding="utf-8")


replace(
    "README.md",
    "`python3 scripts/check_money_filter_guard.py . --repo-name KingVacua/pre-push-audit`\n"
    "checks that every customer and money script calls the shared `owner_dues` filter\n"
    "and does not copy its own `EXAMPLE-`, demo or KingVacua skip rule (rule P121,\n"
    "K-204).\n\nA repository over",
    "`python3 scripts/check_money_filter_guard.py . --repo-name KingVacua/pre-push-audit`\n"
    "checks that every customer and money script calls the shared `owner_dues` filter\n"
    "and does not copy its own `EXAMPLE-`, demo or KingVacua skip rule (rule P121,\n"
    "K-204).\n\n"
    "`python3 scripts/check_owner_dues_issue_guard.py . --repo-name KingVacua/pre-push-audit`\n"
    "checks that `owner_dues.find_existing_issue` treats closed month issues as\n"
    "existing and `list_issues` requests `state=all`, so a closed `owner-dues:<month>`\n"
    "issue still blocks a second dues issue (rule P122, K-205).\n\nA repository over",
)
replace(
    "README.md",
    "| `scripts/check_workflow_liveness.py` | Dead workflow guard",
    "| `scripts/check_owner_dues_issue_guard.py` | Owner dues issue guard — rule P122: reads `scripts/owner_dues.py` when present and fails when `find_existing_issue` filters issues by state or stops calling `body_has_marker`, when `list_issues` does not request `\"state\": \"all\"`, or when the `owner-dues:%s` marker constant is missing or changed; each finding names the file, line and K-205; a repository without `owner_dues.py` is skipped (`tests/test_owner_dues_issue_guard.py` proves the closed-skip and open-only fixtures fail, the clean fixture and absent file pass, CLI output and a break test on the real `owner_dues.py`; `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` run it; K-205). |\n| `scripts/check_workflow_liveness.py` | Dead workflow guard",
)
replace(
    "README.md",
    "\n## Payment ledger",
    "\n| P122 | `owner_dues.find_existing_issue` must treat any open or closed `owner-dues:<month>` marker issue as the month's existing issue, and `list_issues` must request `\"state\": \"all\"`. The guard reads `scripts/owner_dues.py`, fails a state filter in `find_existing_issue`, a missing `body_has_marker` call, a `list_issues` query without `\"state\": \"all\"`, or a changed `MARKER = \"owner-dues:%s\"` with file, line and K-205; a repository without `owner_dues.py` is skipped (`scripts/check_owner_dues_issue_guard.py`; `tests/test_owner_dues_issue_guard.py` proves the closed-skip and open-only fixtures fail, the clean fixture and absent file pass, the CLI output and a break test on the real `owner_dues.py`; `scripts/check_all.py`, `.github/workflows/pre-push-audit.yml` and `.github/workflows/check-workflows.yml` run it; K-205). |\n\n## Payment ledger",
)
replace(
    "docs/OPERATIONS.md",
    "the exact allow list with one-line reasons is in the script (`tests/test_money_filter_guard.py`; K-204).\n\n## Workflow YAML and shell checks",
    "the exact allow list with one-line reasons is in the script (`tests/test_money_filter_guard.py`; K-204).\n"
    "- Owner dues issue guard: run `python3 scripts/check_owner_dues_issue_guard.py . --repo-name KingVacua/pre-push-audit` after changing `scripts/owner_dues.py`. P122 fails with the file, line and K-205 when `find_existing_issue` filters issues by state or stops calling `body_has_marker`, when `list_issues` does not request `\"state\": \"all\"`, or when the `owner-dues:%s` marker constant changes; a repository without `owner_dues.py` is skipped (`tests/test_owner_dues_issue_guard.py`; K-205).\n\n## Workflow YAML and shell checks",
)
replace(
    "docs/SERVICE-RUNBOOK.md",
    "and keeps an exact allow list with one-line reasons in the script (K-204).\n- Rolling windows:",
    "and keeps an exact allow list with one-line reasons in the script (K-204).\n"
    "- Owner dues issue check: run `python3 scripts/check_owner_dues_issue_guard.py . --repo-name KingVacua/pre-push-audit` after changing `scripts/owner_dues.py`. P122 fails when `find_existing_issue` filters issues by state or stops calling `body_has_marker`, when `list_issues` does not request `\"state\": \"all\"`, or when the `owner-dues:%s` marker constant changes, names the file, line and K-205, and skips a repository without `owner_dues.py` (K-205).\n- Rolling windows:",
)
replace(
    "reports/guard-breaks-2026-12-17.md",
    "| Guard | Checker or guard location | Break test | Damage simulated | Result |\n| --- | --- | --- | --- | --- |\n",
    "| Guard | Checker or guard location | Break test | Damage simulated | Result |\n| --- | --- | --- | --- | --- |\n"
    "| P122 | `scripts/check_owner_dues_issue_guard.py` | `tests/test_owner_dues_issue_guard.py::OwnerDuesIssueGuardP122Test.test_open_only_query_fails_with_p122_and_k205`; `tests/test_owner_dues_issue_guard.py::OwnerDuesIssueGuardP122Test.test_closed_state_skip_fails_with_p122_and_k205`; `tests/test_owner_dues_issue_guard.py::OwnerDuesIssueGuardP122Test.test_clean_fixture_and_repo_without_owner_dues_pass`; `tests/test_owner_dues_issue_guard.py::OwnerDuesIssueGuardP122Test.test_this_repo_has_zero_findings`; `tests/test_owner_dues_issue_guard.py::OwnerDuesIssueGuardP122Test.test_cli_reports_file_line_and_summary`; `tests/test_owner_dues_issue_guard.py::OwnerDuesIssueGuardP122Test.test_break_state_filter_in_real_owner_dues_fails`; `tests/test_owner_dues_issue_guard.py::OwnerDuesIssueGuardP122Test.test_wired_into_check_all_knowledge_workflow_readme_and_docs` | `owner_dues.find_existing_issue` that skips closed issues, or `list_issues` that lists only open issues, fails P122 with the file, line and K-205; the clean fixture and a repository without `owner_dues.py` pass, the current repo reports zero findings, and injecting a state filter or changing `state=all` to `state=open` in the real `scripts/owner_dues.py` fails P122 (K-205) | pass |\n",
)
replace(
    "scripts/check_all.py",
    "P120 in `check_date_rollover_guard.py`, and P121 in `check_money_filter_guard.py`.",
    "P120 in `check_date_rollover_guard.py`, P121 in `check_money_filter_guard.py`, and P122 in `check_owner_dues_issue_guard.py`.",
)
replace(
    "scripts/check_all.py",
    "    (\"P121\", \"check_money_filter_guard.py\"),\n)",
    "    (\"P121\", \"check_money_filter_guard.py\"),\n    (\"P122\", \"check_owner_dues_issue_guard.py\"),\n)",
)
replace(
    "scripts/check_all.py",
    "try:\n    import check_money_filter_guard\nexcept (Exception, SystemExit) as error:\n    check_money_filter_guard = _import_failed(\n        \"check_money_filter_guard\", \"P121\", \"check_money_filter_guard.py\", error\n    )",
    "try:\n    import check_money_filter_guard\nexcept (Exception, SystemExit) as error:\n    check_money_filter_guard = _import_failed(\n        \"check_money_filter_guard\", \"P121\", \"check_money_filter_guard.py\", error\n    )\n"
    "try:\n    import check_owner_dues_issue_guard\nexcept (Exception, SystemExit) as error:\n    check_owner_dues_issue_guard = _import_failed(\n        \"check_owner_dues_issue_guard\", \"P122\", \"check_owner_dues_issue_guard.py\", error\n    )",
)
replace(
    "scripts/check_all.py",
    "    findings += _call_checker(\n        \"check_money_filter_guard\",\n        check_money_filter_guard,\n        \"check_findings\",\n        \"P121\",\n        \"check_money_filter_guard.py\",\n        (root, repo_name),\n        timeout=timeout,\n    )\n    findings += check_intake_rehearsal(root, repo_name)",
    "    findings += _call_checker(\n        \"check_money_filter_guard\",\n        check_money_filter_guard,\n        \"check_findings\",\n        \"P121\",\n        \"check_money_filter_guard.py\",\n        (root, repo_name),\n        timeout=timeout,\n    )\n"
    "    findings += _call_checker(\n        \"check_owner_dues_issue_guard\",\n        check_owner_dues_issue_guard,\n        \"check_findings\",\n        \"P122\",\n        \"check_owner_dues_issue_guard.py\",\n        (root, repo_name),\n        timeout=timeout,\n    )\n    findings += check_intake_rehearsal(root, repo_name)",
)
replace(
    "scripts/knowledge_check.py",
    "    121: \"check_money_filter_guard\",\n}",
    "    121: \"check_money_filter_guard\",\n    122: \"check_owner_dues_issue_guard\",\n}",
)
target = Path("tests/test_check_all.py")
text = target.read_text(encoding="utf-8")
old = "\"check_money_filter_guard.py\"):"
new = "\"check_money_filter_guard.py\", \"check_owner_dues_issue_guard.py\"):"
if text.count(old) != 2:
    raise SystemExit("expected two test_check_all anchors, got %d" % text.count(old))
target.write_text(text.replace(old, new), encoding="utf-8")
replace(
    "tests/test_generated_drift.py",
    "        self.assertEqual(report[\"source_range\"], (1, 204))",
    "        self.assertEqual(report[\"source_range\"], (1, 205))",
)
replace(
    "tests/test_generated_drift.py",
    "        self.assertIn(\"rule range K-1..K-204\", summary)",
    "        self.assertIn(\"rule range K-1..K-205\", summary)",
)
replace(
    "plans/knowledge/ci-causes.md",
    "Guard: manual - `tests/test_money_hardening.py::SkippedFolderMoneyPathTest` locks the shared filter across all money paths and outside billing; `tests/test_owner_dues.py` locks the same-month marker and closed issue block; `tests/test_money_breaks.py` runs real processes and fails if a second dues issue for one month or an own-repo billing can open.",
    "Guard: P121 and P122 - `scripts/check_money_filter_guard.py` scans every customer and money script and fails a copied skip or `EXAMPLE-` rule with file, line and K-204 (`tests/test_money_filter_guard.py`, including a break test on `money_summary.py`); `scripts/check_owner_dues_issue_guard.py` reads `scripts/owner_dues.py` and fails a state filter in `find_existing_issue` or a `list_issues` query that is not `state=all` with file, line and K-205 (`tests/test_owner_dues_issue_guard.py`, including a break test on the real `owner_dues.py`). `tests/test_owner_dues.py` and `tests/test_money_breaks.py` still lock the same-month marker and closed issue block.",
)
replace(
    "plans/knowledge/ci-causes.md",
    "Prevention (K-204): keep the billable-folder skip rule in `scripts/owner_dues.py` only. Call its shared helper from every path that reads customer folders or writes a money, report, ledger, cancel, mail, status or onboarding result. Do not hardcode `EXAMPLE-`, demo or own-repo checks in another script, keep the allow list exact with one-line reasons, and run `python3 scripts/check_money_filter_guard.py . --repo-name KingVacua/pre-push-audit` before merging any customer or money script change.",
    "Prevention (K-204): keep the billable-folder skip rule in `scripts/owner_dues.py` only. Call its shared helper from every path that reads customer folders or writes a money, report, ledger, cancel, mail, status or onboarding result. Do not hardcode `EXAMPLE-`, demo or own-repo checks in another script, keep the allow list exact with one-line reasons, and run `python3 scripts/check_money_filter_guard.py . --repo-name KingVacua/pre-push-audit` before merging any customer or money script change.\n\n"
    "## 2027-01-01 - closed month could be billed twice because owner dues skipped closed issues (K-205) - pre-push-audit\n\n"
    "Seen: 2027-01-01\n\n"
    "Symptom: after a monthly dues issue was closed, running owner dues again for the same month could open a second issue and bill the same customers twice.\n\n"
    "Status: closed.\n\n"
    "Cause (K-205): `owner_dues.find_existing_issue` skipped issues with `state == \"closed\"`, and `list_issues` had to request all states, but no review-time rule stopped a later change from restoring a closed-state skip, removing the marker check, or changing `state=all` to `state=open`; only tests in `tests/test_owner_dues.py` and `tests/test_money_breaks.py` covered it.\n\n"
    "Evidence: before this change `scripts/` had no `check_owner_dues_issue_guard.py` and `scripts/check_all.py` ran only rules P1 to P121; a change that restored `if issue.get(\"state\") == \"closed\": continue` in `find_existing_issue` or changed the `list_issues` query from `state=all` to `state=open` passed every P rule. `tests/fixtures/owner_dues_issue_guard/closed_skip/scripts/owner_dues.py` and `open_only/scripts/owner_dues.py` reproduce both breaks and now fail P122 with the file, line and K-205; `scripts/check_owner_dues_issue_guard.py` reports `0 findings` on the current repository.\n\n"
    "Fixed by: added `scripts/check_owner_dues_issue_guard.py` (P122) to read `scripts/owner_dues.py` when present, require the `MARKER = \"owner-dues:%s\"` constant, require `find_existing_issue` to check `body_has_marker` and not inspect issue state, and require `list_issues` to request `\"state\": \"all\"`; findings name the file, line and K-205. Wired P122 into `scripts/check_all.py`, `scripts/knowledge_check.py`, both workflows, `README.md`, `docs/OPERATIONS.md`, `docs/SERVICE-RUNBOOK.md`, `docs/RUNBOOK.md` and `reports/guard-breaks-2026-12-17.md`. Added `tests/test_owner_dues_issue_guard.py` and fixtures, including a break test that injects a closed-state skip and an open-only query into the real `scripts/owner_dues.py`.\n\n"
    "Did not work: relying only on `tests/test_owner_dues.py` and `tests/test_money_breaks.py`; checking only that the marker string exists without requiring `state=all` or rejecting a state filter; allow-listing `owner_dues.py`; weakening any existing check or editing another repository.\n\n"
    "Guard: P122 - `scripts/check_owner_dues_issue_guard.py` scans `scripts/owner_dues.py` and fails a state filter in `find_existing_issue`, a missing `body_has_marker` call, a `list_issues` query that is not `state=all`, or a changed marker constant with file, line and K-205; `tests/test_owner_dues_issue_guard.py` proves the closed-skip and open-only fixtures fail, the clean fixture and absent file pass, the CLI reports file, line and summary, and a break test fails on the real `owner_dues.py`.\n\n"
    "Prevention (K-205): keep `owner_dues.find_existing_issue` independent of issue state and keep `list_issues` on `state=all`, so any open or closed `owner-dues:<month>` issue blocks a second issue for that month. Run `python3 scripts/check_owner_dues_issue_guard.py . --repo-name KingVacua/pre-push-audit` before merging any `owner_dues.py` change.",
)
