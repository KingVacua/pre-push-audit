# Knowledge base gaps audit - 2026-12-26

Audit of the CI cause knowledge base in `KingVacua/pre-push-audit` at main commit `18868759a602318ff794709471f5ae2c81a043e1` (2026-12-27T00:39:25Z). The knowledge notes are `plans/knowledge/ci-causes.md` (120 K entries). This repository has no second synced copy of the notes. The read-only copies found in 8 other repositories are listed at the end; they were not edited.

## What enforces each entry

- `Guard: Pn` means an automated checker rule enforces the entry. The enforcer is the check script named by that P rule in `README.md`, or the script wired to that rule in `scripts/check_all.py`.
- `Guard: manual - <reason>` means no automated check exists. The enforcer is the row for that entry in `reports/no-automated-guard.md`, which names who must do the step by hand.

## Main knowledge base (`plans/knowledge/ci-causes.md`)

| Entry | One-line cause | Prevention rule | Enforced by |
| --- | --- | --- | --- |
| K-1 | start check used exact content text | yes | `scripts/check_workflows.py` (P1) |
| K-2 | red on main after a green PR | yes | `scripts/check_workflows.py`, `scripts/check_checker_drift.py` (P21) |
| K-3 | gate ran with no test runner | yes | `scripts/check_gate_tools.py` (P41) |
| K-4 | red runs on old commits look like live breaks | yes | `tests/test_live_breaks.py` (P40) |
| K-7 | a repo whose CI ignores the workflow folder cannot catch a workflow break | yes | `scripts/check_workflows.py` (P9) |
| K-8 | pin every action to a full commit SHA | yes | `scripts/check_workflows.py` (P2) |
| K-9 | the workflow checker stopped on a secret it does not need | yes | `scripts/check_workflow_secrets.py` (P39) |
| K-10 | two workflows pushed to main at the same time | yes | `tests/test_workflow_writers.py` (P29) |
| K-11 | stale self-check template copies failed the canonical comparison | yes | `scripts/check_self_check_drift.py` (P22) |
| K-12 | action pins drifted between workflow files | yes | `scripts/check_action_pin_agreement.py` (P24) |
| K-13 | self-check gave every job workflow-level write scopes | yes | `scripts/check_workflow_permissions.py` (P37) |
| K-14 | workflow files had no purpose or state | yes | `scripts/check_workflow_state.py` (P25) |
| K-15 | range-step crons ran once and stopped | yes | `scripts/hardening_rules.py` (P34) |
| K-16 | a schedule stopped ticking with no error | yes | `scripts/check_schedule_freshness.py` (P26) |
| K-17 | a missed schedule waited for the next self-check tick | yes | `scripts/check_self_check_drift.py` (P22) |
| K-18 | weekly audit passed a top-level option after the subcommand | yes | `scripts/check_workflow_arguments.py` (P38) |
| K-19 | freshness lane failed on a registry baseline drift | yes | `scripts/refresh_registry.py`, `scripts/test_refresh_registry.py` (P33) |
| K-20 | customer tests assumed the live folder held only the example | yes | `scripts/check_test_customers.py` (P28) |
| K-21 | CI cause entries were unchecked and had no guard list | yes | `scripts/knowledge_check.py` (P27) |
| K-22 | customer watch docs could drift from the workflow and report script | yes | `scripts/customers_watch.py`, `scripts/operations_check.py` (P30) |
| K-23 | monthly customer report had no payment ask or ready-to-send mail body | yes | `tests/test_customers_watch.py` (P31) |
| K-24 | monthly payment reminder had no owner issue | yes | `tests/test_owner_dues.py` (P32) |
| K-25 | workflow shell expanded untrusted event text inline | yes | `scripts/check_workflow_commands.py` (P36) |
| K-26 | dues issue pointed at a missing mail body | yes | `scripts/owner_dues.py`, `scripts/operations_check.py` (P35) |
| K-27 | GitHub billing block stopped every job before it started | yes | `reports/no-automated-guard.md` line 27 (manual) |
| K-28 | malformed workflow YAML on main stopped every job | yes | `scripts/check_workflow_yaml.py` (P43) |
| K-29 | sh step used the bash-only pipefail option | yes | `scripts/check_workflow_shell.py` (P44) |
| K-30 | public GitHub API rate limit blocked GraphicNovel canon fetch | yes | `reports/no-automated-guard.md` line 26 (manual) |
| K-31 | writer workflow used cancel-in-progress true | yes | `scripts/hardening_rules.py` (P13) |
| K-32 | new workflow missing from VacuaInterval policy registry and reviewed writers | yes | `scripts/check_vacuainterval_registry.py` (P47) |
| K-33 | optional Notion token absent failed state drift instead of skipping | yes | `reports/no-automated-guard.md` line 25 (manual) |
| K-34 | self-check dispatch used workflow display name in URL | yes | `scripts/check_self_check_guard.py` (P46) |
| K-35 | git push through GIT_CONFIG_* env failed authentication | yes | `scripts/check_workflow_git.py` (P45) |
| K-36 | self-check keepalive committed without staging its file | yes | `scripts/check_workflow_git.py` (P45) |
| K-37 | self-check commit failed with empty git identity after rebase | yes | `scripts/check_workflow_git.py` (P45) |
| K-38 | first live self-check ran before script and status folder existed | yes | `scripts/check_self_check_guard.py` (P46) |
| K-39 | Dependabot PR role check failed because the bot actor was not listed | yes | `scripts/check_roles_bot.py` (P49) |
| K-40 | P46 and P22 flagged an app self-check script with no self-heal workflow | yes | `scripts/check_self_check_guard.py` (P46) |
| K-41 | pre-push audit blocked a branch push because the test suite failed | yes | `reports/no-automated-guard.md` line 24 (manual) |
| K-42 | BOOK-VACUA visual asset audit found a registry issue | yes | `reports/no-automated-guard.md` line 23 (manual) |
| K-43 | GDScript parse or compile error in a game script | yes | `reports/no-automated-guard.md` line 22 (manual) |
| K-44 | BOOK-VACUA reconciliation blocked on an open document finding | yes | `reports/no-automated-guard.md` line 21 (manual) |
| K-45 | coverage ratchet fell below the reviewed floor | yes | `reports/no-automated-guard.md` line 20 (manual) |
| K-46 | Playwright Chromium does not support the ubuntu26.04 runner image | yes | `scripts/check_playwright_runner.py` (P50) |
| K-47 | test suite failed on a pushed or pull-request commit | yes | `reports/no-automated-guard.md` line 19 (manual) |
| K-48 | Solidity forge compile or test failed | yes | `reports/no-automated-guard.md` line 18 (manual) |
| K-49 | Godot reported resources still in use at exit | yes | `reports/no-automated-guard.md` line 17 (manual) |
| K-50 | pre-push linter failed on shellcheck or ruff findings | yes | `reports/no-automated-guard.md` line 16 (manual) |
| K-51 | temporary apply workflow patch bundle failed to decode | yes | `reports/no-automated-guard.md` line 15 (manual) |
| K-52 | temporary apply workflow patch did not apply cleanly | yes | `reports/no-automated-guard.md` line 14 (manual) |
| K-53 | GitHub App token refused workflow file push without workflows permission | yes | `reports/no-automated-guard.md` line 13 (manual) |
| K-54 | temporary apply workflow embedded patch script syntax or name error | yes | `reports/no-automated-guard.md` line 12 (manual) |
| K-55 | CI job referenced a test or script path not in the branch | yes | `scripts/check_workflow_paths.py` (P53) |
| K-56 | CI docs truth or wiring check failed on a branch | yes | `reports/no-automated-guard.md` line 11 (manual) |
| K-57 | CI tests failed because required runtime settings were missing | yes | `reports/no-automated-guard.md` line 10 (manual) |
| K-58 | unittest discover failed because the tests directory was not importable | yes | `scripts/check_unittest_discover.py` (P52) |
| K-59 | contract P42 reported a README path that does not exist | yes | `scripts/check_doc_commands.py` (P42) |
| K-60 | Dependabot updater failed with dependency_file_not_found | yes | `scripts/check_dependabot_manifest.py` (P51) |
| K-61 | bridge smoke test readiness check failed | yes | `scripts/check_bridge_ready_guard.py`, `tests/test_bridge_ready_guard.py` (P112) |
| K-62 | scheduled adaptive run hit HTTP 502 Bad Gateway | yes | `scripts/check_scheduled_retry_guard.py`, `tests/test_scheduled_retry_guard.py` (P111) |
| K-63 | temporary apply workflow git bundle was missing or truncated | yes | `scripts/check_bundle_guard.py`, `tests/test_bundle_guard.py` (P110) |
| K-64 | temporary apply workflow hid its error behind a redirected subshell | yes | `scripts/check_redirected_log_guard.py`, `tests/test_redirected_log_guard.py` (P109) |
| K-65 | GDScript lint or format check failed | yes | `scripts/check_gdscript_gate.py`, `scripts/check_all.py` (P72) |
| K-66 | pre-push hook copies drifted from the canonical hook | yes | `scripts/check_hook_drift.py` (P10) |
| K-67 | site payload fixture was stale after a public intake change | yes | `scripts/check_site_payload.py`, `tests/test_site_payload.py` (P71) |
| K-68 | keeper scripts trusted bad inputs and could look clean on empty data | yes | `scripts/check_self_check_guard.py` (P46) |
| K-69 | report and issue scripts trusted bad inputs and unsafe issue text | yes | `tests/test_report_scripts_hardening.py`, `scripts/check_report_guard.py` (P70) |
| K-70 | rehearsal scripts trusted bad inputs and could pass with a changed store or host clock | yes | `tests/test_rehearsal_hardening.py`, `scripts/check_rehearsal_guard.py` (P69) |
| K-71 | workflow shape repeated three old failures: workflow-only path filters, duplicate job commands and broad write permissions | yes | `scripts/check_workflow_shape.py` (P54) |
| K-72 | temporary apply or import workflow returned while applying a patch bundle | yes | `scripts/check_workflow_names.py` (P56) |
| K-73 | shared-file drift check missed the installer, config template, checker script and self-check template workflow | yes | `scripts/check_shared_drift.py` (P57) |
| K-74 | canonical pre-push hook gained the Godot gate while 17 copies stayed old | yes | `scripts/check_shared_drift.py` (P57) |
| K-75 | rehearsal timeout test gave every step a 0.05 second real-time limit | yes | `tests/test_test_timing.py`, `scripts/check_test_timing.py` (P58) |
| K-76 | red run then green on the same commit was not recorded as a flake | yes | `scripts/check_flake_guard.py`, `scripts/check_all.py` (P68) |
| K-77 | test waited on real time inside a tight or shared step timeout | yes | `tests/test_check_time_fragility.py`, `scripts/check_time_fragility.py` (P59) |
| K-78 | cross-repo schedule clash found only after both merges turned main red | yes | `scripts/check_preflight_guard.py`, `scripts/check_all.py` (P67) |
| K-79 | ecosystem schedule minute map missing before a pull request | yes | `scripts/check_all.py` (P60) |
| K-80 | dead or always-failing scheduled workflow stayed silent | yes | `scripts/check_all.py` (P61) |
| K-81 | GitHub dropped scheduled runs for three active workflows | yes | `scripts/check_all.py` (P62) |
| K-82 | own-repo healer covered only one repository and no guard required it elsewhere | yes | `scripts/check_heal_workflow.py`, `scripts/check_all.py` (P63) |
| K-83 | self-check dispatches were cancelled by a shared job concurrency group | yes | `scripts/check_workflow_shape.py` (P64) |
| K-86 | full gate jobs ran past their 10-minute timeout and a nested end-to-end test reran the full suite | yes | `scripts/check_all.py`, `scripts/check_gate_timeout.py` (P66) |
| K-87 | launch-gated scheduled workflows ran or failed red before launch values were set | yes | `scripts/check_launch_gate.py`, `tests/test_launch_gate_guard.py` (P108) |
| K-88 | digest job inherited top-level contents: read and lost issues read | yes | `scripts/check_job_permissions.py`, `scripts/check_all.py` (P73) |
| K-89 | an inherited top-level token hid a missing job scope | yes | `scripts/check_job_permissions.py`, `scripts/check_all.py` (P73) |
| K-90 | ref-only concurrency group let a duplicate run cancel a merge check | yes | `scripts/check_run_cancellation.py`, `scripts/check_all.py` (P74) |
| K-91 | fixed vacua-site kept its temporary P73 and P74 skips | yes | `scripts/check_job_permissions.py`, `scripts/check_all.py` (P73) |
| K-92 | scheduled concurrency group without a ref shared one queue across refs | yes | `scripts/check_scheduled_concurrency.py`, `scripts/check_all.py` (P78) |
| K-93 | workflow-level permissions had no declared baseline or unused write scope | yes | `scripts/check_workflow_permissions.py`, `scripts/check_all.py` (P79) |
| K-94 | a workflow read a secret or variable the repo did not have | yes | `scripts/check_missing_secrets.py` (P81) |
| K-95 | a job with no timeout ran on the 360-minute default | yes | `scripts/check_workflow_timeouts.py`, `scripts/check_all.py` (P83) |
| K-96 | GitHub throttled frequent crons in a low-activity repo | yes | `scripts/check_all.py` (P61) |
| K-97 | branch protection on main refused the self-check status commit | yes | `tests/test_workflow_writers.py` (P29) |
| K-98 | status snapshots moved from protected main to the status branch | yes | `tests/test_workflow_writers.py` (P29) |
| K-99 | open security alerts could return with nobody watching | yes | `tests/test_alert_guard.py` (P84) |
| K-100 | security alert guard stayed only in the canonical repository | yes | `scripts/check_shared_drift.py` (P87) |
| K-101 | scheduled heartbeat committed straight to protected main | yes | `tests/test_workflow_writers.py` (P29) |
| K-102 | Repository Organizer report live pilot failed on the GitHub commit lookup | yes | `scripts/check_organizer_commit_guard.py`, `tests/test_organizer_commit_guard.py` (P107) |
| K-103 | three scheduled report writers pushed straight to protected main | yes | `tests/test_workflow_writers.py` (P29) |
| K-104 | concurrency group keyed on the commit id cancelled nothing | yes | `scripts/check_run_cancellation.py`, `scripts/check_all.py` (P74) |
| K-105 | process rules lived in a survey report instead of a check | yes | `tests/test_process_guard.py` (P88) |
| K-106 | failed runs and PR failures had no triage or safe heal path (P97) | yes | `tests/test_failure_triage.py` (P97) |
| K-107 | stale work had no weekly recycle path (P98) | yes | `tests/test_stale_recycler.py` (P98) |
| K-108 | requirements.txt had unpinned requirements (P99) | yes | `tests/test_process_guard.py` (P99) |
| K-109 | canon-index workflow pushed straight to protected main | yes | `tests/test_process_guard.py` (P88) |
| K-110 | self-check could not dispatch a schedule-only workflow | yes | `tests/test_process_guard.py` (P88) |
| K-111 | process guard stayed red on post-merge main after the self-check fix | yes | `tests/test_process_guard.py` (P88) |
| K-112 | a site fetch 503 was reported as site payload drift | yes | `scripts/check_site_payload.py`, `tests/test_site_payload.py` (P71) |
| K-113 | CI test job installed only pytest and not requirements.txt | yes | `scripts/check_test_requirements.py`, `tests/test_test_requirements.py` (P106) |
| K-114 | requirements install rule stayed manual because no guard scanned pre-push-audit workflows | yes | `scripts/check_test_requirements.py`, `tests/test_test_requirements.py` (P106) |
| K-115 | organizer commit lookup rule stayed manual because no guard read the organizer host or workflow | yes | `scripts/check_organizer_commit_guard.py`, `tests/test_organizer_commit_guard.py` (P107) |
| K-116 | launch gate rule stayed manual because its checker lived only in vacua-site | yes | `scripts/check_launch_gate.py`, `tests/test_launch_gate_guard.py` (P108) |
| K-117 | redirected error guard rule stayed manual because no guard read redirected log steps | yes | `scripts/check_redirected_log_guard.py`, `tests/test_redirected_log_guard.py` (P109) |
| K-118 | bundle guard rule stayed manual because no guard checked git bundle steps | yes | `scripts/check_bundle_guard.py`, `tests/test_bundle_guard.py` (P110) |
| K-119 | scheduled adaptive retry rule stayed manual because K-62 was only classified | yes | `scripts/check_scheduled_retry_guard.py`, `tests/test_scheduled_retry_guard.py` (P111) |
| K-120 | bridge readiness rule stayed manual because K-61 was only classified | yes | `scripts/check_bridge_ready_guard.py`, `tests/test_bridge_ready_guard.py` (P112) |
| K-121 | pytest exit 5 blocked pushes in repos with no Python tests | yes | `scripts/check_godot_pytest_skip_guard.py`, `tests/test_godot_pytest_skip_guard.py` (P113) |
| K-122 | stale pre-push hook shipped in 16 repositories after the P113 fix | yes | `scripts/check_shared_drift.py` (P57) |
| K-123 | site PR #174 failed the permission allowlist test on two new daily workflows | yes | `reports/no-automated-guard.md` line 9 (manual) |
| K-124 | vacua-site commit step ran git commit without identity set in that step | yes | `scripts/check_workflow_git.py` (P45) |

Totals: 120 entries; prevention rule present 120, missing 0; enforced by an automated guard 101; manual 19.

## Gaps found and closed

1. Manual note for a cause now covered by an automated guard: **K-59** had `Guard: manual - ...`, but its prevention rule P42 is an automated check (`scripts/check_doc_commands.py`, wired through `scripts/check_all.py` and P42 in `README.md`). Changed the entry to `Guard: P42 - ...` and regenerated `reports/no-automated-guard.md`. The K-59 row is gone from that report. Manual guards went from 20 to 19 and automated guards from 100 to 101.
2. Entry with no prevention rule: none found. The existing P27 field check (`missing field 'prevention'`) catches it. Added a focused test `tests/test_knowledge_check.py::test_entry_without_prevention_rule_fails` that breaks the rule on purpose.
3. Entry with no guard and no manual note: none found. Every entry has a `Guard:` line, and the P27 check fails an entry with no guard.
4. Check script that no entry refers to: three scripts are named by no K entry. They are listed in `CHECK_SCRIPTS_WITHOUT_ENTRY` in `scripts/knowledge_check.py` with a reason, and are reported below as gaps only Jermont can close.
5. `scripts/knowledge_check.py` now catches these cases on its own:
   - an entry with no prevention rule (P27 field check, with a new focused test);
   - an entry whose `Guard:` names a check script that does not exist in `scripts/`;
   - a `scripts/check_*.py` check script that no K entry names, unless it is listed in `CHECK_SCRIPTS_WITHOUT_ENTRY` with a reason;
   - a manual guard note that names an automated P rule, or a check script that exists in `scripts/`.
6. Added 5 tests to `tests/test_knowledge_check.py` (one for each new rule, including deliberate breaks). Updated the P27 row in `README.md` and the paragraph in `docs/OPERATIONS.md`.

## Gaps not closed here (only Jermont can close)

- `scripts/check_ci_audit_drift.py` is named by no K entry. It guards P23 (root `ci-audit.yml` action pins). Add a K entry that records the cause, or decide the P23 guard needs no K entry.
- `scripts/check_money_cycle.py` is named by no K entry. It is the `money-watchdog` workflow script, not a cause guard. Decide whether it belongs in `scripts/check_*.py` or should be listed differently.
- `scripts/check_pytest_no_tests_guard.py` is a byte-identical duplicate of `scripts/check_godot_pytest_skip_guard.py` (P113, K-121). Only `tests/test_pytest_no_tests_guard.py` uses it. Delete it or wire it to the pre-push audit workflow.
- These P rules in `README.md` have no K entry guarded by them: P3, P4, P5, P6, P7, P8, P11, P12, P14, P15, P16, P17, P18, P19, P20, P23, P48, P55, P65. This audit cannot invent causes for them.
- The synced copies in 8 other repositories are read-only for this repository. They use the old format (`Rule (K-n):` or `Rule:`), have no `Prevention:` or `Guard:` field, and hold stale K entries and K-number collisions (below). Each owning repository must re-sync its copy to the current format.

## Synced copies in other repositories (read only)

| Repository copy | Entries | K ids | Format | Prevention field | Guard field | Drift or gap |
| --- | --- | --- | --- | --- | --- | --- |
| StepOne | 5 | K-7, K-11, K-13, K-14, K-104 | Rule (K-n) | no | no | Old format with no Prevention or Guard field; must re-sync to `plans/knowledge/ci-causes.md`. K ids used here with a different cause than main (K-number collision): K-7, K-13, K-14. |
| VacuaInterval-Canon | 3 | K-15, K-104, K-109 | Rule (K-n) | no | no | Old format with no Prevention or Guard field; must re-sync to `plans/knowledge/ci-causes.md`. K ids used here with a different cause than main (K-number collision): K-15. |
| VacuaInterval | 27 | K-11, K-19, K-20, K-21, K-22, K-23, K-24, K-25, K-26, K-27, K-28, K-29, K-30, K-31, K-32, K-33, K-111 | Rule (K-n) | no | no | Old format with no Prevention or Guard field; must re-sync to `plans/knowledge/ci-causes.md`. K ids used here with a different cause than main (K-number collision): K-19, K-20, K-21, K-22, K-23, K-24, K-25, K-26, K-27, K-28, K-29, K-30, K-31, K-32, K-33, K-111. |
| automations | 4 | K-11, K-12 | Rule (K-n) | no | no | Old format with no Prevention or Guard field; must re-sync to `plans/knowledge/ci-causes.md`. K ids used here with a different cause than main (K-number collision): K-12. |
| my-device | 4 | K-7, K-11, K-12, K-13 | Rule (K-n) | no | no | Old format with no Prevention or Guard field; must re-sync to `plans/knowledge/ci-causes.md`. K ids used here with a different cause than main (K-number collision): K-7, K-12, K-13. |
| vacua-inbox | 3 | K-7, K-11, K-12 | Rule (K-n) | no | no | Old format with no Prevention or Guard field; must re-sync to `plans/knowledge/ci-causes.md`. K ids used here with a different cause than main (K-number collision): K-7, K-12. |
| VacuaInterval-GraphicNovel | 10 | (no K ids) | hardening cause sections | no | no | Separate hardening table; no K entries and no Prevention/Guard fields. Re-sync or fold into the K format. |
| VacuaInterval-RiftWardens | 9 | (no K ids) | hardening cause sections | no | no | Separate hardening table; no K entries and no Prevention/Guard fields. Re-sync or fold into the K format. |

The synced copies were read from the audit snapshots under `work/audit/` in this workspace. No other repository was edited.

## Addendum 2026-12-27 - K-125

Added K-125 (GitHub installation rate limit failed jobs that were fine) with `Guard: manual` and the prevention rule: retry a job that fails with an installation rate limit; never "fix" it by changing code or weaken a check, and CI must not treat that failure as a code break.

Counts after K-125: 121 entries; prevention rule present 121, missing 0; enforced by an automated guard 101; manual 20.
