# AGENTS.md - KingVacua/pre-push-audit

## Process rules

- Work on a branch; never commit to `main`.
- Open a pull request; merge only when every job passed (green). Never merge red.
- Never weaken, skip or remove a check, a rule, a guard or a gate count.
- Leave deploy workflows, other workflows and branch protection alone unless the task names them.
- Add every CI cause or new rule to `plans/knowledge/ci-causes.md` with Seen, Symptom, Cause, Evidence, Fixed by, Did not work, Status and Prevention, and a Guard that is a P rule or `manual - reason`.
- Change a generated file at its source only: `docs/RUNBOOK.md`, `status/*.json`, `status/ecosystem-report.*`, `.github/keepalive.md`, rendered `self-check.yml`.
- Never push to `main` from a script or workflow; write a dated report branch, open a pull request and merge it only on green (`scripts/organizer_report_merge.py`).
- No bypass, no token in argv, no force-push, no `--no-verify` in CI, no `|| true` on a push.

## Local checks before push

- All checks: `python3 scripts/check_all.py . --repo-name KingVacua/pre-push-audit` or `./install.sh audit`.
- Tests: `python3 -m unittest discover -s tests`.
- Knowledge and runbook: `python3 scripts/knowledge_check.py`, then `python3 scripts/make_runbook.py` and `python3 scripts/runbook_check.py`.
- Docs commands: `python3 scripts/check_doc_commands.py . --repo-name KingVacua/pre-push-audit`.
- Workflow guards: `python3 scripts/check_workflows.py . --repo-name KingVacua/pre-push-audit` and `python3 scripts/operations_check.py`.

## When a job fails

- Read the failing job log and the matching K entry in `plans/knowledge/ci-causes.md` (`docs/RUNBOOK.md` lists each K with its "Check first" line).
- Reproduce locally with the commands above, fix the cause, never silence the job, then push and wait for every job to pass.

## Required checks on main

- `audit` (`.github/workflows/pre-push-audit.yml`) and `Render the template and compare` (`.github/workflows/self-check-template.yml`).
- The scheduled report writers (`customers-watch.yml`, `ecosystem-report.yml`, `flake-ledger.yml`) open a pull request and merge only when every check passed.
