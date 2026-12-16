# Workflow report for KingVacua/apollyon-core

Repository: https://github.com/KingVacua/apollyon-core
Date: 2026-12-16

**Read 1 workflow file. Found 1 finding. Worst level: Medium.**

## What was checked

- Every action is pinned to a full commit ID.
- The permission block at the top of each workflow starts empty.
- No workflow grants write permission at the top level.
- Every workflow has a Purpose line and a State line.
- No schedule uses a range with a step.
- No workflow is parked or in an unknown state.

## Files read

- `.github/workflows/ci.yml`

## Findings

### `.github/workflows/ci.yml`

- **Medium, line 13: Top permission block is not empty**
  The top permission block is not empty (contents: read), so it gives permissions to every job.
  **What to do:** Start with `permissions: {}` and give each job only the permissions it needs.
