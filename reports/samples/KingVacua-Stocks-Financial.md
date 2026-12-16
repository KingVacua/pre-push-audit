# Workflow report for KingVacua/Stocks-Financial

Repository: https://github.com/KingVacua/Stocks-Financial
Date: 2026-12-16

**Read 3 workflow files. Found 2 findings. Worst level: Low.**

## What was checked

- Every action is pinned to a full commit ID.
- Every workflow declares permissions at the top or on every job.
- No workflow grants write permission at the top level.
- Every workflow has a Purpose line and a State line (advice).
- No schedule uses a range with a step.
- No workflow is parked or in an unknown state.

## Files read

- `.github/workflows/ci.yml`
- `.github/workflows/pre-push-audit.yml`
- `.github/workflows/self-check.yml`

## Findings

### `.github/workflows/ci.yml`

- **Low, line 7: Top permission block is not empty (advice)**
  Advice only. The top permission block is not empty (contents: read), so it gives permissions to every job. Read-only permissions at the top are a common style choice.
  **What to do:** If you want tighter limits, start with `permissions: {}` and give each job only the permissions it needs.

### `.github/workflows/pre-push-audit.yml`

- **Low, line 12: Top permission block is not empty (advice)**
  Advice only. The top permission block is not empty (contents: read), so it gives permissions to every job. Read-only permissions at the top are a common style choice.
  **What to do:** If you want tighter limits, start with `permissions: {}` and give each job only the permissions it needs.

### `.github/workflows/self-check.yml`

No findings in this file.
