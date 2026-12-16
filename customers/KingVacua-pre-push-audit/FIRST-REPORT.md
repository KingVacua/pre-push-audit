# First report for KingVacua/pre-push-audit

Repository: https://github.com/KingVacua/pre-push-audit
Date: 2026-12-16

## What was checked

- Every action is pinned to a full commit ID.
- Every workflow declares permissions at the top or on every job.
- No workflow grants write permission at the top level.
- Every workflow has a Purpose line and a State line (advice).
- No schedule uses a range with a step.
- No workflow is parked or in an unknown state.

- Workflow files read: 13.

## Counts by severity

- High: 0
- Medium: 0
- Low: 6
- Total: 6

## The three worst findings

- Low: Top permission block is not empty (advice) — `.github/workflows/check-workflows.yml`, line 28.
- Low: Workflow is marked live but only starts by hand (advice) — `.github/workflows/customer-monthly.yml`, line 8.
- Low: Workflow is marked live but only starts by hand (advice) — `.github/workflows/customer-onboard.yml`, line 9.

## What to fix first and why

Fix first: the Low finding in `.github/workflows/check-workflows.yml` at line 28 (Top permission block is not empty (advice)). Why: Low findings are advice only. They do not put this repository at risk, so fix them last or leave them. After High findings, fix Medium findings, then Low advice.

## What you get each month

Each month you get a new workflow report with the same checks and a list of new findings for $19.77 per month.
