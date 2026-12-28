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
- a missing or very thin README;
- a missing plain how-to-run section in the README;
- top-level files with no clear place.

The GitHub host sends GET requests only to GitHub. The folder host reads only
the folder on disk. The dry run without `--save` writes nothing anywhere,
inside or outside this repository.

## The switches

The settings live in [config/organizer.json](../config/organizer.json). It has
these switches and one host value per repository:

- `enabled` at the top is the master switch.
- Each entry in `repositories` has one `enabled` switch for that repository.
- `allow_template_pull_requests` at the top is the template write switch. It
  is `false` by default. It is separate from the master switch: the template
  tool opens no pull request unless this switch is `true` and the repository
  is on.
- Each entry has a `host` value: `github` (the default when it is left out)
  or `folder`.

The master switch and the repository switch must both be `true` before the
organizer is on for a repository. The default is off: the master switch is
`false` and every repository switch is `false`. The template write switch is
`false` in the shipped config.

The `host` value says where the code lives:

- `github` reads the GitHub API. It reports labels, unlabeled issues, quiet
  issues and branches, missing templates, and the README rules.
- `folder` reads a plain folder of files on disk. It needs a `path` value in
  the same entry, either an absolute path or a path relative to this repository
  root. It makes no network calls. It reports the same lines; the labels,
  issues and branches lines are `none` because a plain folder has none.

The report says which host it read with a `host:` line. The rest of the report
has the same shape and the same plain lines for both hosts.

A missing settings file means the organizer is off for every repository.

To turn the organizer on for one repository, set the master switch to `true`
and set that repository's `enabled` switch to `true`. Leave the other
repositories at `false`. To turn it off again, set the repository switch or the
master switch back to `false`.

Bad setting values are refused with one plain line. For example, a switch that
is not `true` or `false`, an unknown `host`, a folder entry with no `path`, a
repository name that is not `owner/name`, a duplicate repository, an unknown
key or a broken JSON file makes the script exit 2 and change nothing.

A folder entry looks like this:

```json
{"repository": "local/my-app", "enabled": true, "host": "folder", "path": "/home/me/my-app"}
```

When a GitHub repository in `uptime/repos.txt` has no entry in the organizer
settings, the run prints one plain line saying it is not listed for the
organizer. That way a new repository is noticed.

## Run the dry run

```bash
python3 scripts/repo_organizer.py --dry-run
```

Use `--settings <path>` to read another settings file, and `--today
YYYY-MM-DD` to set the date used for the 30-day quiet test.

When a repository is off, the script prints one line that says so and does
nothing. When the settings file is missing, it prints one line that says the
organizer is off for every repository.

For `github` entries the script reads the repository facts through the public
GitHub API. Set `GITHUB_TOKEN` or `GH_TOKEN` to avoid the anonymous rate
limit. No token is required for public repositories. The `folder` host needs
no token and no network.

## Daily report

Once a day at 12:07 UTC, `.github/workflows/organizer-report.yml` runs
`python3 scripts/repo_organizer.py --dry-run --save`. The run writes the same
report to `reports/organizer/<YYYY-MM-DD>.md` and
`reports/organizer/<YYYY-MM-DD>.json` in this repository. The Markdown file
starts with the date and one summary line: how many repositories were read,
how many were switched off and how many findings were found in total. Each
repository section shows its host and the plain report lines. The JSON file
holds the same data.

Each open issue with no label is shown on one line with its number, its title
and a Markdown link to the issue. For example:

```text
  issues with no label: #66 "Fix the login button" - [open issue #66](https://github.com/KingVacua/pre-push-audit/issues/66)
```

The GitHub host reads the title and `html_url` from the open issues list. When
one issue has no title or no link in that list, the host sends at most one
`GET` request for that issue. When the title still cannot be read, the line
says `(title was not read)` with a plain link built from the repository name
and issue number, and the rest of the report still finishes.

In the JSON file each repository entry has `unlabeled_issues`: one entry for
each open issue with no label, with `number`, `title` and `url` next to each
other. The `title` is `null` when it could not be read and `url` is the issue
link. The `lines` list in the same entry holds the same Markdown report line.

Right after the summary line the report has a part called "Change since the
last report". It has three lists: new findings, findings fixed since the last
report, and findings still open. It compares against the newest earlier report
that is already on main, found in `reports/organizer/`. A finding is matched
by repository, rule and target (issue number, file path, label or branch
name), not by line position, so a finding that moves is still the same finding.
When no earlier report exists, the report says so plainly and lists every
finding as new. The same three lists are under `change` in the JSON file.

The workflow commits only those two report files to a branch and opens one
pull request. It never pushes to main. It has no new switch and changes no
repository it reads. A second run on the same day replaces that day's files.
A finding is shown in the report and the run summary line; it never fails the
job. The report pull request merges on green, and only a red report waits for a
person.
KingVacua/pre-push-audit is the pilot repository and it is on.
KingVacua/db-hygiene-audit is the second repository and it is on.

To make the same files by hand, run:

```bash
python3 scripts/repo_organizer.py --dry-run --save
```

Use `--reports-dir <path>` to write the files to another folder. Without
`--save`, the script prints the report and writes nothing.

## Add the missing templates

The organizer can add one issue template and one pull request template to a
repository that has neither. The preview writes nothing and makes no network
call. It prints the exact two files with their full content and path for one
named repository. Run it for either live repository:

```bash
python3 scripts/organizer_templates.py --preview --repo KingVacua/pre-push-audit
python3 scripts/organizer_templates.py --preview --repo KingVacua/db-hygiene-audit
```

The two files are `.github/ISSUE_TEMPLATE/issue.md` and
`.github/PULL_REQUEST_TEMPLATE.md`. Read the full content in the preview
before you turn the write switch on.

The write switch is `allow_template_pull_requests` at the top of
[config/organizer.json](../config/organizer.json). It is `false` by default
and stays `false` in the merged config. To allow one template pull request,
a person sets it to `true` after reading the preview, runs the write once,
and sets it back to `false`. The repository must also be on in the same
settings file.

```bash
python3 scripts/organizer_templates.py --write --repo KingVacua/pre-push-audit
```

The write mode opens exactly one pull request per repository on a new branch
named `organizer-templates-<YYYY-MM-DD>`. It refuses plainly and opens no pull
request when the switch is off, when the repository is not listed or is off,
when the repository already has an issue template or a pull request template,
or when the branch already exists. It never force-pushes and never overwrites
an existing template.

The pull request title is `Add the missing issue and pull request templates`.
The body names the two files and says a person must review the pull request
and merge it by hand. The tool never merges a template pull request and the
pull request has no auto-merge marker. Content changes never auto-merge.

The daily report path and the label path do not change.

## Add a new host later

The rules sit in `scripts/organizer_core.py` and make no network call. A host
is one small adapter in `scripts/organizer_hosts.py`. To add a host:

1. Write a reader that returns the same fact keys as `folder_facts` and
   `github_facts`.
2. Add the host name to `HOSTS` in `scripts/organizer_hosts.py`.
3. Let `scripts/repo_organizer.py` call the new reader for that host.
4. Add tests with fake data, and add the host name to the docs and the
   settings check.

The report lines do not change, because every host goes through
`build_report_lines` in the core.

A GitLab or Bitbucket adapter is the next host to add.

## Tests

```bash
python3 -m unittest tests.test_repo_organizer tests.test_repo_organizer_hosts tests.test_repo_organizer_report tests.test_organizer_templates
```

The tests prove that off means nothing, on means the report lines, bad setting
values are refused with a plain line, a missing settings file means off, the
dry run writes nothing, and `--save` writes and replaces the day's two report
files. The template tests prove that the preview writes nothing, the switch
off refuses, the switch on opens exactly one pull request, an existing
template is refused, and a repository that already has both templates gets no
pull request.
