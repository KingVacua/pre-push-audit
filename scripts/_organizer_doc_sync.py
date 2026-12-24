#!/usr/bin/env python3
import os


def replace_once(path, old, new):
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    count = text.count(old)
    if count != 1:
        raise SystemExit("%s: expected one match, got %d" % (path, count))
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text.replace(old, new, 1))


def main():
    if not os.path.isfile(".github/workflows/organizer-doc-sync.yml"):
        raise SystemExit("run from the PR branch checkout")
    replace_once(
        "docs/OPERATIONS.md",
        "The table lists 70 scheduled triggers across 61 scheduled workflow files",
        "The table lists 71 scheduled triggers across 62 scheduled workflow files",
    )
    replace_once(
        "docs/OPERATIONS.md",
        "not counted in the 70 scheduled triggers or 61 scheduled workflow files",
        "not counted in the 71 scheduled triggers or 62 scheduled workflow files",
    )
    replace_once(
        "docs/OPERATIONS.md",
        "| `KingVacua/pre-push-audit` | learn-causes (`.github/workflows/learn-causes.yml`) | day 2 at 06:23 | `reports/learned/{date}.md` in the run and run summary, with GitHub API quota failures listed separately from causes; no commit. | No monthly learned-causes report; new failure groups are not listed. |\n",
        "| `KingVacua/pre-push-audit` | learn-causes (`.github/workflows/learn-causes.yml`) | day 2 at 06:23 | `reports/learned/{date}.md` in the run and run summary, with GitHub API quota failures listed separately from causes; no commit. | No monthly learned-causes report; new failure groups are not listed. |\n"
        "| `KingVacua/pre-push-audit` | organizer report (`.github/workflows/organizer-report.yml`, `scripts/repo_organizer.py`) | daily at 06:07 (12:07 UTC) | Run summary, `reports/organizer/<YYYY-MM-DD>.md` and `.json` committed only to a branch and one pull request; never pushes to main. Prints one summary line with repositories read, repositories switched off and findings in total; each repository shows its host and the plain report lines; a finding never fails the job. | No daily organizer report pull request; run `python3 scripts/repo_organizer.py --dry-run --save` by hand. |\n",
    )
    replace_once(
        "README.md",
        "| `scripts/repo_organizer.py` | Repository Organizer switch and dry-run report \u2014 reads `config/organizer.json` with one master switch, one switch per repository and one `host` per repository (`github` by default, or `folder` with a `path`); prints one off line for a repository that is off, and for a repository that is on prints the host it read, the labels it would add, issues with no label, issues and branches quiet for 30 days or more, missing templates, a missing or very thin README, the README how-to-run section and top-level files with no clear place; prints one plain line for a watched GitHub repository with no settings entry; `--dry-run` prints the report and writes nothing anywhere (P90, P91) |",
        "| `scripts/repo_organizer.py` | Repository Organizer switch and dry-run report \u2014 reads `config/organizer.json` with one master switch, one switch per repository and one `host` per repository (`github` by default, or `folder` with a `path`); prints one off line for a repository that is off, and for a repository that is on prints the host it read, the labels it would add, issues with no label, issues and branches quiet for 30 days or more, missing templates, a missing or very thin README, the README how-to-run section and top-level files with no clear place; prints one plain line for a watched GitHub repository with no settings entry; `--dry-run` prints the report and writes nothing anywhere; `--save` also writes the report and summary to `reports/organizer/<YYYY-MM-DD>.md` and `.json` and replaces that day's files on a second run (P90, P91, P92) |",
    )
    print("DOC_SYNC_OK")


if __name__ == "__main__":
    main()
