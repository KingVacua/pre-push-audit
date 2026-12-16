# To-do list

Project: the KingVacua GitHub repositories. 18 repos, branch main, owner KingVacua.
Kept for Jermont Powell. Last update: 2026-12-16 05:43.

This file is public on purpose, so a research tool such as Perplexity can read it at:
https://raw.githubusercontent.com/KingVacua/pre-push-audit/main/TODO.md

## Recent changes

Newest first. Ask a reader for this section to see what is new.

- 2026-12-16 05:43: new rule P25. Every workflow in `.github/workflows` must declare a one-line purpose and a backed-up state: `live` (not only dispatch), `gated` (names its switch or secret in `# Gate:`), or `parked` (names what brings it back in `# Bring back:`). A visible exemption file `.github/workflow-state-exemptions.txt` lists a workflow and why. pre-push-audit's six workflows now declare `live`; the nightly P25 step is on pre-push-audit first while the other 17 repos get their state lines, and the Monday audit reports them in the meantime. 314 tests.
- 2026-12-16 04:45: new rule P24. The nightly check now compares every action used in a repo's canonical `.github/workflows` files. An action that uses a moving ref, or more than one SHA across the workflows, fails the nightly check, even when the root `ci-audit.yml` does not use that action. 287 tests.
- 2026-12-16 03:50: new rule P23. The nightly check now compares the action pins in the root `ci-audit.yml` template with the pins for the same action in each repo's canonical workflows. A template pin that can move, or that differs from a canonical workflow, fails the nightly check. 268 tests.
- 2026-12-15 21:38: new achievement calculator. `scripts/achievements.py` reads `achievements/catalog.json`, gives each repo XP, a level and one next step, and leaves out achievements that do not apply to a repo. First run on 18 repos: 50% average, levels Builder to Standard. The weekly audit now appends the scoreboard to the issue and summary and keeps the issue open while a repo has an open achievement. 252 tests, 16 of them for the calculator.
- 2026-12-14 20:14: fixed two workflows saving at the same time. In Orca and here, every job that commits to main now shares one place in line (`status-writers-main`), and a refused save re-syncs and tries once more before it fails out loud. Cause kept as K-10 in `plans/knowledge/ci-causes.md`. Both heartbeats green on main.
- 2026-12-14 23:00: new rule P20. The checker now reads the tests of every one of the 18 repos and reports a test class or a test function that the runner would skip, such as a class whose name does not start with `Test` and that is no `unittest.TestCase`. Before this, a repo needed its own copy of the guard. It found nothing on the 18 repos today, so no repo needs a change. 150 tests.
- 2026-12-14 22:20: no secret is needed for uptime or for Notion. Each repo with a schedule now heals itself: its own `self-check.yml` runs with its own token, re-runs or re-enables its own workflows, and writes its own `status/health.json`. The heartbeat here only reads those files and writes one report. The Notion step in VacuaInterval skips cleanly when the key is absent. The generator now writes exactly the workflow the job runs: the git identity comes from the environment, the status step stages the whole folder with `git add -A`, and each push takes the other commit first. A render therefore cannot undo a fix.
- 2026-12-14 21:30: the `workflow checker` on main was red at the step `Check every repository`, because that step stopped on a missing `GH_TOKEN` secret before it checked anything. It now reads the 18 repositories from `contract/contract.json`, so no secret is needed. That let the check run for the first time: it found one real gap, `apollyon-core` had no workflow, and that repo now has `ci.yml`. 121 tests.
- 2026-12-14 18:40: the repos now share one contract. `contract/contract.json` says what each repo must have, when to write it and who writes it. `status/contract-state.json` holds the open items and one short note per reader. First run: 18 repos, 2 ready, 17 open (16 keepalive files, 1 dependabot file). 110 tests.
- 2026-12-14 12:45: the 24/7 layer is built. A heartbeat runs every 15 minutes and writes status/health.json. A weekly workflow audit runs on Mondays and opens an issue. The checker now holds 19 rules, with 84 tests.
- 2026-12-14 12:28: vacua-site is ready to go live. Signup sends one confirmation email. The canon panel is built but off, because Canon has no approved character yet.
- 2026-12-14 12:00: the hardening batch finished. 19 pull requests merged on 18 repos.
- 2026-12-14 11:06: file created with the audit findings.

Status: every repo has a workflow. Each repo with a schedule heals itself with its own token, so no secret is needed for that.

## 1. Waiting on Jermont

- [ ] Optional: add NOTION_TOKEN to VacuaInterval. Nothing waits on it. The file check runs without it, and the Notion compare turns on by itself once the key exists. The key needs one Notion integration that has access to his page, shared with the page in Notion.
- [ ] Turn on branch protection or a ruleset for main. No repo has one. Several jobs write to main, and they now take one turn each (one shared group per repo), so protection is safe to add.
- [ ] Decide what apollyon-core is for. It now has CI that checks its keepalive and dependabot files, so the checker is quiet. Add the test command to that job when code lands.
- [ ] Go live with vacua-site: a Resend account and key, the Render blueprint click, then move the free database to a paid plan before sharing the link.
- [ ] Give one canon character, a name and one line. The site panel and the game chapter both wait on this.

## 2. Then

- [ ] Add a check that a repository new on GitHub is in the contract. `scripts/repo_list.py` warns in the run log; nothing stops a new repo from waiting.
- [ ] When a repo gains a `schedule:`, add it to `uptime/health-table.json` with a `self_check` plan, then run `python3 scripts/self_check.py render`. The other 14 repos have no schedule, so they need no self-check.
- [ ] One playable chapter in RiftWardens, so the game and the book open together.
- [ ] Fix the Orca README test count. It says 17 standard-library tests, the real count is 88.
- [ ] Delete the stale branch chore/pin-actions-to-shas in 10 repos.

## 3. Done

- [x] Write the 17 missing contract files (16 keepalive files, this repo's included, and apollyon-core's dependabot file), one pull request per repo. 18 repos ready, 0 open.
- [x] Audit all 18 repos: 172 findings, every one fixed or reported.
- [x] Harden: permissions, secrets off the command line, fail-loud secret guards, concurrency, timeouts, wider scopes cut, 68 pins commented, schedules spaced, Dependabot in 17 repos.
- [x] 24/7 layer: heartbeat every 15 minutes, self-heal once, monthly keepalive, maintenance window 02:00 to 03:00 America/Chicago, no two jobs on the same minute.
- [x] Weekly workflow audit on Mondays, with an issue when it finds something.
- [x] 20 workflow rules with 150 tests, run in the nightly check and the weekly audit.
- [x] One repo contract with a state file every tool reads, a renderer with a manifest, 25 tests, and a protected-path guard for my-device and vacua-inbox.
- [x] vacua-site: confirmation email, one canon panel, /healthz readiness, DEPLOY.md, 29 tests.
- [x] Pin all actions to a full commit SHA (P10).
- [x] Every repo runs a workflow check when a workflow file changes (P9).
- [x] Two jobs no longer fight over main: one shared queue per repo, and a refused save retries once (K-10).

## How this file is kept

The assistant updates it after each batch of work and in the 08:00 note. Anyone may ask for a change to it.
