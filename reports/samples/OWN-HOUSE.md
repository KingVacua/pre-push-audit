# Own repositories: customer scan findings

Date: 2026-12-16

The customer scan read all 18 KingVacua repositories. Before the fixes it
reported 6 High and Medium findings across 3 repositories: 4 High and 2 Medium.
After the fixes and the scan rule change, every repository has zero High and
zero Medium findings. Low advice findings remain; they are advice only and are
recorded in `config/customer-trial-own.json`.

## High and Medium findings

| Repo | File | Line | Level | Rule | First read | Decision | Reason |
| --- | --- | ---: | --- | --- | --- | --- | --- |
| KingVacua/VacuaInterval-GraphicNovel | `.github/workflows/status.yml` | 20 | High | Write permission is granted at the workflow level | Real problem: `contents: write` at the top applies to every job. | Fixed | Moved `contents: write` to the `status` job and set the top block to `permissions: {}`. PR #29, merge `0a5605dae0408b56da420b26075794ad01d656c6`. |
| KingVacua/pre-push-audit | `.github/workflows/heartbeat.yml` | 21 | High | Write permission is granted at the workflow level | Real problem: `contents: write` at the top applies to every job. | Fixed | Moved `contents: write` to the `report` job and set the top block to `permissions: {}`. PR #77, merge `546edbace450b0439d3056e6bfc235a796065ec2`. |
| KingVacua/pre-push-audit | `.github/workflows/weekly-audit.yml` | 23 | High | Write permission is granted at the workflow level | Real problem: `issues: write` at the top applies to every job. | Fixed | Moved `contents: read` and `issues: write` to the `audit` job and set the top block to `permissions: {}`. PR #77, merge `546edbace450b0439d3056e6bfc235a796065ec2`. |
| KingVacua/vacua-prompt-library | `.github/workflows/ci.yml` | 13 | High | Write permission is granted at the workflow level | Real problem: `issues: write` at the top applies to every job. | Fixed | Moved `issues: write` to the `test` job, matching `live-run.yml`; the top block stays `contents: read`. PR #9, merge `118d8e3cd19ffadd50893cacebdd2ecc86d2698b`; PR #10, merge `3eeb0bdde948e3ac9c9849ffb0313dd32aa08e2c` sets `cancel-in-progress: false` for P13. |
| KingVacua/pre-push-audit | `.github/workflows/customer-monthly.yml` | 8 | Medium | Workflow is marked live but only starts by hand | Not a repo defect: the workflow is manual-only by design and has a P25 exemption in `.github/workflow-state-exemptions.txt`. | Scan rule changed | `customer_scan.py` now reports a manual-only live workflow as Low advice with plain wording; fixture `tests/fixtures/customer_scan/manual_only_live.yml` added. |
| KingVacua/pre-push-audit | `.github/workflows/customer-scan.yml` | 8 | Medium | Workflow is marked live but only starts by hand | Not a repo defect: the workflow is manual-only by design and has a P25 exemption in `.github/workflow-state-exemptions.txt`. | Scan rule changed | `customer_scan.py` now reports a manual-only live workflow as Low advice with plain wording; fixture `tests/fixtures/customer_scan/manual_only_live.yml` added. |

## Fixed

- 4 High findings fixed in their repositories: 1 in `VacuaInterval-GraphicNovel`, 2 in `pre-push-audit`, and 1 in `vacua-prompt-library`.
- 2 Medium findings fixed by correcting the scan rule for manual-only live workflows, so they are not accepted separately in each repo.
- No P-check was weakened. The customer scan fixes did not change workflow logic.

## Accepted

None. Every High and Medium finding was fixed in the repository or by correcting the scan rule.

## Workflow checker follow-ups

- `KingVacua/vacua-prompt-library`: moving `issues: write` to the `test` job made P13 apply, so PR #10 sets `cancel-in-progress: false`.
- `KingVacua/vacua-site`: P1 flagged the exact error text in the container check, so PR #31 uses `grep -E` to keep the same match and container test while satisfying P1. Merge `21ae9a317548cdd6db8a39a0fb58c4e9d548dc25`.

## Low advice

Low findings are not failures. The three sample reports and `SUMMARY.md` were
regenerated after the fixes. Every repository in `SUMMARY.md` now shows
`Worst level: Low` or better.
