# The repo contract

One file answers three questions for every repository:

1. **What** must this repo have? (`contract/contract.json`, `needs`)
2. **When** must it be written? (`weekly`, `on-change` or `manual`)
3. **Who** writes it? (`bot` or `owner`)

Every tool reads the same file, so no tool has to guess. The checker, the weekly
audit, the heartbeat and a person all see the same list.

## The three kinds of need

| Kind | Meaning | Example |
| --- | --- | --- |
| `file` | A file at a fixed path, written from `contract/templates/` | `.github/keepalive.md` |
| `rule` | Proved by the checker, not by a file | P9 workflow check |
| `setting` | A repository setting; only the owner can change it | Dependabot alerts |

A `bot` need means a tool writes the exact content. No workflow here pushes to
another repo, so the commit still needs someone with write access.

## Who reads what

| Reader | Command | Gets |
| --- | --- | --- |
| One repo, before a push | `contract.py plan .` | Its own list, with a fix sentence per item |
| The weekly audit | `contract.py state <clones> --out status/contract-state.json` | One state file and short messages |
| The nightly checker | `contract.py state clones` | The same state file, in the run summary |
| A tool that writes files | `contract.py render <checkout> --out out/contract` | The exact files plus `manifest.json` |
| A person | `contract.py message` | The messages only |

The state file is the shared channel. It holds one list of open needs and a few
short messages, each with a reader (`to`), a reason (`when`), a due date (`due`)
and a count. A tool reads the state file instead of calling the other tools.

## When a file is due

| `when` | Meaning |
| --- | --- |
| `weekly` | The Monday audit writes it, or reports it again. `due` is the next Monday 09:11 UTC. |
| `on-change` | The repo's own job writes it when a workflow file changes. |
| `manual` | Only the owner can do it. No tool writes it, ever. |

## Protected paths

A repo may list `protected` globs. A matching path is reported and is never
written, by any tool. `my-device` and `vacua-inbox` protect `data/**` and
`.github/workflows/**`, so the data path filters stay in the owner's hands.

`contract.py check` fails when a repo needs a file under its own protected
paths, so this mistake cannot land.

## Documented exclusions

A public repository that is not ready for the checker can be listed under the
top-level `excluded` object in `contract/contract.json` instead of `repos`.
Each entry needs the repository `owner/name`, a `reason` that says why it is not
covered, and a `follow_up` that says what must happen before it moves to
`repos`:

```json
"excluded": {
  "KingVacua/example": {
    "reason": "Why covering it now is not safe or not cheap.",
    "follow_up": "What to fix or decide, then remove this entry and add the repo to repos."
  }
}
```

`contract.py check` fails when an excluded entry has no reason or follow-up, or
when a repository is in both `repos` and `excluded`. `scripts/repo_list.py`
prints one notice for a documented exclusion instead of a warning, so the gap
stays visible without making the workflow checker fail. Excluded repositories
are not checked and get no needs; remove the entry when the follow-up is done.

## Add a repo

1. Add its `owner/name` to `uptime/repos.txt`, so the audit clones it.
2. Add the same name to `repos` in `contract/contract.json` with `role` and
   `needs`. Leave a `note` when the repo is special.
3. Run `python3 scripts/contract.py check`. It fails while the two lists
   disagree.

## Run it

```bash
python3 scripts/contract.py check                  # the contract is consistent
python3 scripts/contract.py plan . --all           # one checkout, every need
python3 scripts/contract.py state clones --out status/contract-state.json
python3 scripts/contract.py render . --out out/contract --dry-run
```

A `render` writes into `out/contract/`, not into the repo. Copy the file from
the manifest when you agree with it, so a tool never commits on its own.

## Change a template

Edit the file in `contract/templates/`, then run `plan` on one repo. A file is
compared with its template only when the need sets `"compare": true`. The two
shipped needs set it to false, because the heartbeat appends a line to
`keepalive.md` and a repo adds its own ecosystems to `dependabot.yml`. For those
needs the template is the starting point, and only the file's presence is
checked.
