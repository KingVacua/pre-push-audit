# Pre-Push Audit Checklist — VacuaInterval

Every push to a GitHub remote must clear all six automated gates below before
it leaves the machine. The hook enforces them; this checklist is the human
review layer that mirrors it. If any item fails, the push is blocked — fix it
or use the documented break-glass path with explicit approval.

## Automated gates (enforced by `hooks/pre-push-audit.sh`)

| # | Gate | What it verifies | Blocking condition |
|---|------|------------------|--------------------|
| 1 | Merge conflicts | No merge/cherry-pick/revert in progress, no unmerged index entries (`git ls-files -u`), no leftover `<<<<<<<` / `>>>>>>>` markers in tracked files, and a trial merge (`git merge-tree`) against the remote reports no conflicts | Any pending or predicted conflict |
| 2 | Working tree | Nothing staged (`git diff --cached`) and nothing unstaged (`git diff`); untracked files produce a warning, not a block | Any uncommitted change |
| 3 | Branch divergence | `git rev-list --left-right --count remote...local` is behind 0; if behind, a trial merge tells you whether pulling will conflict | Behind the remote at all |
| 4 | Linters | `npm run lint` / eslint / prettier / ruff / flake8 / golangci-lint / `go vet` / shellcheck — scoped to the files actually being pushed | Any linter exits non-zero |
| 5 | Test suite | `npm test` (CI=true) / `make test` / `pytest -q` / `go test ./...` / `cargo test`, auto-detected, with timeout | Any test failure or timeout |
| 6 | Headless Godot checks | When both game check scripts are present and `GODOT_BIN`, `godot` or `godot4` is available, runs the play-through and play-guide drift checks | Any check fails or times out; skipped with a plain line when the scripts or Godot are absent |

## Human review (before approving the push)

- [ ] Commit messages follow the repo convention and describe the real change.
- [ ] Branch name matches the team convention (feature/fix/chore prefix).
- [ ] No secrets, tokens, keys, or `.env` files in the diff (`git diff --staged`).
- [ ] No debug code, commented-out blocks, or `TODO` introduced silently.
- [ ] Large files or binary assets are intentional (check what the push carries).
- [ ] Changes to shared modules are coordinated with whoever owns them.
- [ ] If the audit log shows repeated blocks on the same gate, fix the pattern,
      not the symptom (e.g., commit before pushing, pull --rebase daily).

## Break-glass policy

- `git push --no-verify` bypasses the hook. It is reserved for:
  hotfixes under time pressure, and pushes the hook itself cannot evaluate
  (e.g., object-format migrations).
- Every bypass should be logged in the PR description with the reason.
- Never disable the hook permanently to avoid a failing gate; fix the gate.

## Records

- Each push attempt appends one JSON line to `.git/pre-push-audit.log`
  (`ts`, `result`, `fails`, `warnings`) — a durable record of what the
  audit caught and when.
- The same audit runs in CI (`.github/workflows` copy of `ci-audit.yml`),
  so a bypassed gate is still caught server-side.
