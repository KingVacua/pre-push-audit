# To-do list

Project: the KingVacua GitHub repositories. 18 repos, branch main, owner KingVacua.
Kept for Jermont Powell. Last update: 2026-12-14 12:05.

This file is public on purpose, so a research tool such as Perplexity can read it at:
https://raw.githubusercontent.com/KingVacua/pre-push-audit/main/TODO.md

## Recent changes

Newest first. Each line says what changed and when. Ask a reader for this section to see what is new.

- 2026-12-14 12:05: fixed the rule label on the pins line. Pins are P2 in the checker, not P10; P10 is the new hook drift check.

- 2026-12-14 12:00: the hardening batch is done. 19 pull requests merged on 18 repos. Main is green everywhere. The 24/7 layer is being built now.
- 2026-12-14 11:25: added this Recent changes section.
- 2026-12-14 11:06: file created with the audit findings.

Status: the repos are green. The audit found 172 small gaps. All of them are fixed except the items below.

## 1. In progress

- [ ] Build the 24/7 layer in pre-push-audit: a heartbeat every 15 minutes that writes status/health.json, a self-heal that re-runs a failed scheduled job once, a monthly keepalive commit so GitHub does not switch off scheduled jobs after 60 days of quiet, and a maintenance window from 02:00 to 03:00 America/Chicago.
- [ ] Space out the scheduled jobs so no two start on the same minute.

## 2. Waiting on Jermont

- [ ] Add the GH_TOKEN secret to pre-push-audit. Fine-grained, Contents read on the 18 repos. The nightly checker is red until this exists.
- [ ] Add the NOTION_TOKEN secret to VacuaInterval, read on the state page. The drift job now stops at once and names the secret.
- [ ] Turn on Dependabot alerts in all 18 repos. They are off, so no alert can be read.
- [ ] Turn on secret scanning and push protection in automations. The other 17 have it.
- [ ] Decide on branch protection or a ruleset for main. No repo has one now. Orca heartbeat writes to main.
- [ ] Decide the schedule budget. automations and VacuaInterval still run several times an hour.
- [ ] Decide what to do with apollyon-core. It is an empty duplicate of ApollyonCore and has no workflows.

## 3. Next, not started

- [ ] Turn the audit checklist into checker rules P11 and up, so a new repo or a new workflow is tested before it lands.
- [ ] Add a weekly audit run that writes this file's status line.
- [ ] Fix the Orca README test count. It says 17 standard-library tests, the real count is 88. Writes to that path return 403.
- [ ] Delete the stale branch chore/pin-actions-to-shas in 10 repos.

## 4. Done

- [x] Add a permission block to the 7 workflow files that had none.
- [x] Take the Render key and GH_TOKEN off the command line.
- [x] Add the fail-loud NOTION_TOKEN check to state-drift.yml.
- [x] Add concurrency and timeouts to the 11 shared pre-push-audit.yml copies.
- [x] Add concurrency to Orca heartbeat.yml.
- [x] Set persist-credentials false on 16 checkouts.
- [x] Add timeouts to the jobs that had none.
- [x] Cut 5 permission blocks that were too wide.
- [x] Make 5 secret checks name the missing secret.
- [x] Add a release comment to 68 pinned actions.
- [x] Move 3 schedule collisions and 3 jobs that started at minute 00.
- [x] Add .github/dependabot.yml to 17 repos. The first grouped updates open this week.
- [x] Pin all actions to a full commit SHA (P2).
- [x] Every repo runs a workflow check when a workflow file changes, on pull request and on push to main (P9).
- [x] Run the checker on all 17 repos: 0 findings (was 52).
- [x] Fix the Godot headless job in VacuaInterval-RiftWardens.

## How this file is kept

The assistant updates it after each batch of fixes and in the 08:00 note. Anyone may ask for a change to it.
