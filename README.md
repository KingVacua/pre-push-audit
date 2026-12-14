# Pre-Push Audit Gate — VacuaInterval

A Git `pre-push` hook that blocks any push until the repository passes a
five-point audit: merge-conflict state, working-tree cleanliness, branch
divergence against the remote, linters, and the local test suite.

## What it enforces

1. **Merge conflicts** — no merge/cherry-pick/revert in progress, no unmerged
   paths, no leftover conflict markers, and a *trial merge* against the remote
   (`git merge-tree`) that predicts conflicts before you pull.
2. **Working tree** — nothing staged or unstaged. Untracked files warn only.
3. **Divergence** — the pushed branch must not be behind the remote; if it is,
   the hook tells you whether `git pull --rebase` will conflict.
4. **Linters** — `npm run lint`, eslint, prettier, ruff, flake8,
   golangci-lint, `go vet`, and shellcheck — auto-detected, run only against
   the files the push actually carries.
5. **Tests** — `npm test`, `make test`, `pytest`, `go test ./...`, or
   `cargo test`, auto-detected, with a timeout.

Failures print the exact problem plus the command output tail, then block the
push with a per-gate summary table.

## Install

```bash
cd your-repo
/path/to/pre-push-audit/install.sh          # installs .git/hooks/pre-push
./install.sh audit                          # optional: verify with a manual run
```

Any pre-existing `pre-push` hook is backed up, not overwritten
(`install.sh uninstall` restores it).

## Manual audit (no push)

```bash
./install.sh audit                          # or: bash hooks/pre-push-audit.sh --check
```

Runs every gate against the current branch and its upstream. Useful in CI —
see `ci-audit.yml` (copy to `.github/workflows/`).

## Configure

Copy `.pre-push-audit.conf.example` to `.pre-push-audit.conf` at the repo root
and uncomment what you want to change: enable/disable individual gates, set
timeouts, or point the audit log elsewhere. Environment switches also work for
one-off runs: `PRE_PUSH_AUDIT_SKIP_TESTS=1 git push ...`.

## Break-glass

`git push --no-verify` skips the hook entirely. Use sparingly — the CI copy of
the audit still runs server-side, and each attempt is recorded.

## Audit log

Every attempt appends one JSON line to `.git/pre-push-audit.log`:

```json
{"ts":"2026-11-14T18:22:31Z","result":"blocked","fails":["tests — make test exited 2"],"warnings":1}
```

## Files

| File | Purpose |
|------|---------|
| `hooks/pre-push-audit.sh` | The audit engine (installed as `.git/hooks/pre-push`) |
| `install.sh` | install / audit / status / uninstall |
| `.pre-push-audit.conf.example` | Configuration template |
| `CHECKLIST.md` | Human checklist mirroring the automated gates |
| `ci-audit.yml` | Copy-and-go GitHub Actions workflow for other repositories |
| `scripts/check_workflows.py` | Workflow checker — rules P1–P9 |
| `scripts/check_hook_drift.py` | Hook checker — rule P10: a repo's `hooks/pre-push-audit.sh` must match the canonical copy |
| `.github/workflows/check-workflows.yml` | Nightly run of rules P1–P10 on every KingVacua repo |
| `.github/workflows/pre-push-audit.yml` | Live workflow — runs the audit on every push to this repo |

## Requirements

- bash 3.2+ (macOS default works), git 2.20+
- The trial-merge conflict prediction needs git 2.38+; older git falls back to
  a plain behind/ahead check with a warning.
