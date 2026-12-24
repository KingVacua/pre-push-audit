# Repository Organizer

The Repository Organizer is a service feature that tidies a customer
repository. This first piece is only the switch and a dry run. It writes
nothing to any repository.

## What it will organize

When a repository is on, the organizer will:

- add clear labels on issues and pull requests from a small standard set
  (`bug`, `enhancement`, `documentation`, `question`, `help wanted`,
  `good first issue`);
- keep a few plain issue groups;
- list open issues and old branches that have gone quiet for 30 days or more,
  as a report only. It never closes an issue or branch without a yes;
- add one issue template and one pull request template when they are missing;
- add one plain README page that says what the repository does and how to run
  it.

The dry run prints what it would do for each repository that is on:

- labels it would add;
- open issues with no label;
- open issues quiet for 30 days or more;
- branches quiet for 30 days or more;
- missing issue and pull request templates;
- a missing plain README.

The dry run sends GET requests only to GitHub. It writes nothing anywhere,
inside or outside this repository.

## The switches

The settings live in [config/organizer.json](../config/organizer.json). It has
two kinds of switch:

- `enabled` at the top is the master switch.
- Each entry in `repositories` has one `enabled` switch for that repository.

Both must be `true` before the organizer is on for a repository. The default
is off: the master switch is `false` and every repository switch is `false`.

A missing settings file means the organizer is off for every repository.

To turn the organizer on for one repository, set the master switch to `true`
and set that repository's `enabled` switch to `true`. Leave the other
repositories at `false`. To turn it off again, set the repository switch or the
master switch back to `false`.

Bad setting values are refused with one plain line. For example, a switch that
is not `true` or `false`, a repository name that is not `owner/name`, a
duplicate repository, an unknown key or a broken JSON file makes the script
exit 2 and change nothing.

## Run the dry run

```bash
python3 scripts/repo_organizer.py --dry-run
```

Use `--settings <path>` to read another settings file, and `--today
YYYY-MM-DD` to set the date used for the 30-day quiet test.

When a repository is off, the script prints one line that says so and does
nothing. When the settings file is missing, it prints one line that says the
organizer is off for every repository.

The script reads the repository facts through the public GitHub API. Set
`GITHUB_TOKEN` or `GH_TOKEN` to avoid the anonymous rate limit. No token is
required for public repositories.

## Tests

```bash
python3 -m unittest tests.test_repo_organizer
```

The tests prove that off means nothing, on means the report lines, bad setting
values are refused with a plain line, a missing settings file means off, and
the dry run writes nothing.
