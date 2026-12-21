# Shared-file drift check (P65)

Date: 2026-12-21

`scripts/check_shared_drift.py` checks the canonical shared-file list in
`config/shared-files.json` against every contract repository. Rule P57 keeps
its per-repository check for listed repositories. Rule P65 adds a cross-repo
check: for every copy path in the table, it checks every contract repository
that has a file at that path, whether or not the table lists that repository
under the entry.

P65 compares bytes exactly with canonical `KingVacua/pre-push-audit` `main`.
When the table says `render` (the templated `.github/workflows/self-check.yml`),
it renders the expected text from the canonical template and compares bytes.
A differing copy fails with repository, path and byte difference. A repository
that has an existing copy at a shared path but is not listed under that entry
also fails. A repository that does not have a file at the path is left to P57,
which reports listed files that are missing.

The script reports only. It never edits another repository. Sync a drifted
copy through one small pull request after
`python3 scripts/check_all.py <repo> --repo-name KingVacua/<name> --skip-p26`
passes.

## Rule wording

P65: For every path in canonical `config/shared-files.json`,
`scripts/check_shared_drift.py` must check every contract repository that has a
file at that path, not only repositories listed under that entry. Compare bytes
exactly with canonical `KingVacua/pre-push-audit` main (`render` only for
templated `self-check.yml`). Fail with repository, path, and byte difference
when a copy differs. Also fail when a repository has an existing copy at a
shared path but is not listed under that entry. Never auto-edit another
repository; sync through a PR after
`scripts/check_all.py <repo> --repo-name KingVacua/<name> --skip-p26` passes.

## Schedule and command

`.github/workflows/pre-push-audit.yml` runs P65 every Wednesday at 10:33 UTC
(`33 10 * * 3`) and by hand with `workflow_dispatch`. The scheduled job clones
the 18 contract repositories fresh from their public `main` branches, uses no
token or secret, and runs:

```bash
python3 scripts/check_shared_drift.py . \
  --repo-name KingVacua/pre-push-audit \
  --clones clones \
  --table config/shared-files.json \
  --canonical-dir . \
  --contract contract/contract.json \
  --p65
```

It prints one finding line for each differing or unlisted copy, then one
summary line. On a clean run the summary line is:

```text
ok (18 repos, 94 copies, 0 drift)
```

A differing copy prints a line that names the repository, path and byte
difference, then the summary line ends with `drift` and the run exits 1. For
example, a fixture copy that differs by 8 bytes prints:

```text
KingVacua/Alpha/install.sh:2: P65 KingVacua/Alpha install.sh differs from canonical KingVacua/pre-push-audit main install.sh by 8 bytes (38 bytes here, 46 bytes there). Sync through a PR after scripts/check_all.py <repo> --repo-name KingVacua/<name> --skip-p26 passes (K-84).
drift (2 repos, 6 copies, 1 drift)
```

A run that cannot clone a contract repository or cannot read the table fails
and never prints `ok`.

## Fresh-clone run

On 2026-12-21 the command was run on fresh `main` clones of all 18 contract
repositories. The exact summary line was:

```text
ok (18 repos, 94 copies, 0 drift)
```

The 94 copies are the 54 hook, installer and config-example copies in 18 repos,
4 copies of `scripts/check_workflows.py` (`StepOne`, `my-device`,
`pre-push-audit` and `vacua-inbox`, all listed under the workflow-checker
entry), 4 template-checker copies, 7 self-check-script copies, 7 heal-script
copies, 7 self-check workflow copies, 4 self-check template workflow copies,
and 7 heal-workflow copies.
