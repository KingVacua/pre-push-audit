# To-do list

Project: the KingVacua GitHub repositories. 18 repos, branch main, owner KingVacua.
Kept for Jermont Powell. Last update: 2026-12-14.

This file is public on purpose, so a research tool such as Perplexity can read it at:
https://raw.githubusercontent.com/KingVacua/pre-push-audit/main/TODO.md

## Recent changes

Newest first. Each line says what changed and when. Ask a reader for this section to see what is new.

- 2026-12-14 11:25: added this Recent changes section.
- 2026-12-14 11:06: file created with the audit findings.

Status: the repos are green. An audit on 2026-12-14 found 172 small gaps in 70 workflow files. The automation is fixing them now.

## 1. Open work, automated

- [ ] Add a permission block to 7 workflow files that have none. Give each the least it needs.
- [ ] Take two secrets off the command line: ApollyonCore/ci.yml line 83, pre-push-audit/check-workflows.yml line 78. Pass them through env instead.
- [ ] Add a fail-loud check for NOTION_TOKEN to VacuaInterval/state-drift.yml line 25. Stop the job at once and name the missing secret.
- [ ] Add concurrency and a timeout to the 11 shared pre-push-audit.yml copies.
- [ ] Add concurrency to Orca heartbeat.yml. That timer job commits to main.
- [ ] Set persist-credentials false on 16 checkout steps that never push.
- [ ] Add a timeout to 20 jobs that have none.
- [ ] Cut 5 permission blocks that are wider than the job uses.
- [ ] Make 5 secret checks name the missing secret.
- [ ] Add a release comment to 68 pinned actions. Comment only.
- [ ] Space out 3 schedule collisions and 3 jobs that start at minute 00.
- [ ] Check the 2 workflows that only listen on the branch book-vacua/secure-ingress-v1. Fix only if the trigger is clearly wrong.
- [ ] Add a .github/dependabot.yml to 17 repos. Weekly, grouped.

## 2. Waiting on Jermont

- [ ] Add the GH_TOKEN secret to pre-push-audit. Fine-grained, Contents read on every repo. The nightly checker is red until this exists.
- [ ] Add the NOTION_TOKEN secret to VacuaInterval, read on the state page. The state drift job cannot run without it.
- [ ] Turn on Dependabot alerts in all 18 repos. They are off, so no alert can be read.
- [ ] Turn on secret scanning and push protection in automations. The other 17 have it.
- [ ] Decide on branch protection or a ruleset for main. No repo has one now. Orca heartbeat writes to main.
- [ ] Decide the schedule budget. Three workflows each start 96 runs a day.
- [ ] Decide what to do with apollyon-core. It is an empty duplicate of ApollyonCore and has no workflows.

## 3. Next, not started

- [ ] Build the 24/7 layer in pre-push-audit: a heartbeat, a self-heal re-run of failed scheduled work, a monthly keepalive so GitHub does not switch off scheduled jobs after 60 days of quiet, and a text to Jermont when a job is down twice in a row.
- [ ] Set a maintenance window: 02:00 to 03:00 America/Chicago, no fix or deploy work.
- [ ] Turn the audit checklist into checker rules P11 and up, so a new repo or a new workflow is tested before it lands.
- [ ] Add a weekly audit run that writes this file's status line.
- [ ] Fix the Orca README test count. It says 17 standard-library tests, the real count is 88. Writes to that path return 403.
- [ ] Delete the stale branch chore/pin-actions-to-shas in 10 repos.

## 4. Done

- [x] Pin all 68 actions to a full commit SHA across the repos (P10).
- [x] Every repo runs a workflow check when a workflow file changes, on pull request and on push to main (P9).
- [x] Run the checker on all 17 repos: 0 findings (was 52).
- [x] Fix the Godot headless job in VacuaInterval-RiftWardens.

## How this file is kept

The assistant updates it after each batch of fixes and in the 08:00 note. Anyone may ask for a change to it.
