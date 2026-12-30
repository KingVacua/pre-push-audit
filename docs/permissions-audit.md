# Workflow permissions audit

`scripts/permissions_audit.py` reads every file at `.github/workflows/` in every
repository in `contract/contract.json` and reports workflow permissions. It is
read-only. It never edits another repository, a workflow, a run or an issue.

A workflow should ask for the smallest scope it uses. A top-level
`permissions:` block sets the default for every job. A job-level block replaces
the top-level block for that job. A write scope that no step uses is a standing
risk: a compromised step could use that write access.

## What the audit records

For every workflow file it records:

- the repository, workflow file and workflow name;
- whether a top-level `permissions:` block exists, and its exact value when it
  does (for example `{}`, `read-all`, `write-all`, or `contents: read`);
- every job-level `permissions:` block with the job name and exact value.

A workflow with a job-level block still counts as having no top-level block
when the top-level key is missing.

## Finding kinds

### No block (reported, does not fail `--check`)

The workflow has no top-level `permissions:` block, so each job inherits the
repository default, which may be read and write.

Fix: add `permissions: {}` at the top level, then add only the read scopes the
workflow needs. Grant a write scope only on the job that uses it.

### Write-all (hard, fails `--check`)

The workflow or a job sets `permissions: write-all`. This grants every scope,
including scopes no step uses.

Fix: replace `write-all` with `permissions: {}` and add only the exact scopes
each job needs. For example, a job that reads the repository asks for
`contents: read`, not `write-all`.

### Unused write (reported, does not fail `--check`)

A scope is set to `write` and no step in the workflow has a call that needs it.
The audit looks at each step for the calls that need these scopes:

- `issues`: issue or label writes through `gh issue`, `gh label` or the issues
  API;
- `pull-requests`: pull request writes through `gh pr` or the pulls API;
- `contents`: commit, push, tag or release writes such as `git commit`,
  `git push` or a release action;
- `packages`: package publish calls such as `npm publish`, `twine upload`,
  `docker push` or GitHub Packages URLs;
- `id-token`: OIDC calls such as cloud login actions or
  `ACTIONS_ID_TOKEN_REQUEST_URL`;
- `actions`: artifact delete calls through a delete-artifact action or the
  artifacts API;
- plus `checks`, `deployments`, `pages` and `statuses` when their API calls or
  deploy actions appear.

Fix: remove the write scope, or change it to `read` when the steps only read.
If a step does need the write, make the call clear in the step or keep the
scope on that job only.

### Widened job (reported, does not fail `--check`)

A job-level `permissions:` block grants `write` for a scope that the top-level
block does not grant (top-level `read`, `none`, omitted, or `read-all`). The
job token has more access than the workflow default.

Fix: keep the job at the top-level access when it does not need to write. If
the job does need the write, keep the top-level block read-only and record why
that job needs the scope in a short comment beside the job block.

### Untrusted checkout (hard, fails `--check`)

A workflow runs on `pull_request_target` or `workflow_run` and has a checkout
step. These triggers run with a repository token and can expose secrets or
write access. Checking out code from the pull request or workflow run can run
untrusted code with that token.

Fix: use `pull_request` when the job only needs to read the change. If the job
must run on `pull_request_target` or `workflow_run`, do not check out untrusted
code in the privileged job. Split the work into two jobs: a read-only job on
`pull_request` that checks out and builds, and a second job on the privileged
trigger that reads only the published result and does not run untrusted code.

## Summary line and exit codes

Report mode prints one summary line and one Markdown table, and exits 0:

```text
Permissions audit: N workflows across M repos; X findings: A no block, B write-all, C unused write, D widened job, E untrusted checkout.
```

`--check` runs the same scan and exits 1 only on the two hard kinds:
`write-all` and `untrusted checkout`. The other three kinds are reported but do
not fail the run. A contract read error or bad argument exits 2.

## Commands

```text
# Report all contract repositories (read-only through the GitHub API)
python3 scripts/permissions_audit.py --contract contract/contract.json

# Check mode for CI: fails only on write-all and untrusted checkout
python3 scripts/permissions_audit.py --contract contract/contract.json --check

# Scan local checkouts without the API
python3 scripts/permissions_audit.py --clones clones --check

# One repository or JSON
python3 scripts/permissions_audit.py --repo KingVacua/Orca
python3 scripts/permissions_audit.py --json
```

`.github/workflows/permissions-audit.yml` runs `--check` every Thursday at
03:37 America/Chicago (09:37 UTC) and by hand with `workflow_dispatch`. It uses
the authenticated token `secrets.GH_TOKEN || github.token` to read repository
archives and never writes another repository.

## Tests

`tests/fixtures/permissions_audit/` holds one fixture for each case: clean, no
block, write-all, unused write, widened job and `pull_request_target` checkout.
`tests/test_permissions_audit.py` uses local fixtures only, with no network. It
locks the recorded fields, each finding kind, the summary line, report-mode
exit 0, `--check` exit 1 on the two hard kinds, `--check` exit 0 on soft-only
findings, and the contract-error exit 2.
