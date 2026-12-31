from pathlib import Path


def sub(path, old, new):
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    if old not in text:
        raise SystemExit("missing anchor in %s: %r" % (path, old[:80]))
    p.write_text(text.replace(old, new, 1), encoding="utf-8")


# 1. contract/contract.json
sub("contract/contract.json", '"updated": "2026-12-14"', '"updated": "2026-12-30"')
anchor = '  "about": "One list of what each repo must have, when it must be written, and who writes it. scripts/contract.py reads this file. Edit it here, never in the tools.",\n'
excluded = '''  "excluded": {
    "KingVacua/kalshi-trading-bot": {
      "reason": "Covering it opens a large workflow repair: its 3 workflows have 57 check_all findings in a local run (P2, P3, P9, P13, P17, P25, P37, P45, P60, P73, P78 and P83; the checker skips P25 for other repos, leaving 51), plus 6 P24 pin findings, and the permissions audit adds 3 unused-write findings.",
      "follow_up": "Fix the workflow findings in KingVacua/kalshi-trading-bot, or make it private, then remove this exclusion and add it to repos with its needs."
    },
    "KingVacua/perplexity-mcp-tools": {
      "reason": "It has no workflow files; adding it to repos would fail P9 and P24 until that repository gains a workflow, and this change is limited to KingVacua/pre-push-audit.",
      "follow_up": "Add a minimal .github/workflows/ci.yml there that runs on push and pull_request, or make it private, then remove this exclusion and add it to repos with its needs."
    }
  },
'''
sub("contract/contract.json", anchor, anchor + excluded)

# 2. scripts/contract_model.py
old = '''        for pattern in spec.get("protected") or []:
            if not isinstance(pattern, str) or pattern.startswith("/") or ".." in pattern.split("/"):
                problems.append("repo %s: protected pattern %r must be relative" % (name, pattern))
    return problems
'''
new = '''        for pattern in spec.get("protected") or []:
            if not isinstance(pattern, str) or pattern.startswith("/") or ".." in pattern.split("/"):
                problems.append("repo %s: protected pattern %r must be relative" % (name, pattern))
    excluded = data.get("excluded")
    if excluded is not None:
        if not isinstance(excluded, dict):
            problems.append("`excluded` must be an object")
        else:
            for name, spec in excluded.items():
                if not isinstance(name, str) or len(name.split("/")) != 2 or not all(name.split("/")):
                    problems.append("excluded repo %s must be owner/name" % name)
                if name in repos:
                    problems.append("repo %s is in both `repos` and `excluded`" % name)
                if not isinstance(spec, dict):
                    problems.append("excluded repo %s must be an object" % name)
                    continue
                for field in ("reason", "follow_up"):
                    value = spec.get(field)
                    if not isinstance(value, str) or not value.strip():
                        problems.append("excluded repo %s: field %s must be a non-empty string" % (name, field))
    return problems
'''
sub("scripts/contract_model.py", old, new)

# 3. scripts/repo_list.py
sub(
    "scripts/repo_list.py",
    "GitHub is asked as well, without a token, for the public repositories of the\nsame owner. A repository that GitHub shows and the contract does not list is a\nwarning: it must be added to the contract before the checker covers it. A\nnetwork error is a warning too, because the check itself does not need GitHub.",
    "GitHub is asked as well, without a token, for the public repositories of the\nsame owner. A repository that GitHub shows and the contract does not list is a\nwarning unless `contract/contract.json` records it in `excluded` with a reason\nand a follow-up note; an excluded repository gets one plain notice instead. A\nnetwork error is a warning too, because the check itself does not need GitHub.",
)
old = '''def warnings_for(repos, listed):
    """What the checker must say about the difference between the two lists."""
    known, seen = set(repos), set(listed)
    out = []
    for name in sorted(seen - known):
        out.append(
            "`%s` is public on GitHub but not in the contract, so the checker does not cover "
            "it. Add it to contract/contract.json." % name
        )
    for name in sorted(known - seen):
        out.append(
            "`%s` is in the contract but GitHub does not show it as public. A private "
            "repository needs the `GH_TOKEN` secret." % name
        )
    return out
'''
new = '''def excluded_repos(path):
    """The documented excluded repositories and their reason and follow-up note."""
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    excluded = data.get("excluded") if isinstance(data, dict) else None
    if excluded is None:
        return {}
    if not isinstance(excluded, dict):
        raise ValueError("%s has an `excluded` field that is not an object." % path)
    out = {}
    for name, spec in excluded.items():
        if not isinstance(name, str) or not NAME.match(name):
            raise ValueError("%s has an excluded name that is not `owner/name`: %r" % (path, name))
        if not isinstance(spec, dict):
            raise ValueError("%s exclusion %s must be an object." % (path, name))
        for field in ("reason", "follow_up"):
            value = spec.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError("%s exclusion %s needs a non-empty `%s`." % (path, name, field))
        out[name] = {"reason": spec["reason"], "follow_up": spec["follow_up"]}
    return out


def warnings_for(repos, listed, excluded=None):
    """What the checker must say about the difference between the two lists."""
    known, seen = set(repos), set(listed)
    documented = set(excluded or {})
    out = []
    for name in sorted(seen - known):
        if name in documented:
            continue
        out.append(
            "`%s` is public on GitHub but not in the contract, so the checker does not cover "
            "it. Add it to contract/contract.json." % name
        )
    for name in sorted(known - seen):
        out.append(
            "`%s` is in the contract but GitHub does not show it as public. A private "
            "repository needs the `GH_TOKEN` secret." % name
        )
    return out


def notices_for(listed, excluded):
    """One plain notice for each documented exclusion GitHub still shows as public."""
    out = []
    for name in sorted(set(listed) & set(excluded or {})):
        spec = excluded[name]
        out.append(
            "`%s` is excluded from the contract. Reason: %s Follow-up: %s"
            % (name, spec["reason"], spec["follow_up"])
        )
    return out
'''
sub("scripts/repo_list.py", old, new)
old = '''    try:
        repos = contract_repos(args.contract)
    except (OSError, ValueError) as error:
        print("::error::%s" % error, file=sys.stderr)
        return 2

    for name in repos:
        print(name)

    for owner in sorted({name.split("/")[0] for name in repos}):
        try:
            listed = public_repos(owner, opener=opener)
        except Exception as error:  # a network error must not stop the check
            print(
                "::warning::Could not list the public repositories of %s: %s. "
                "The contract list is used." % (owner, error),
                file=sys.stderr,
            )
            continue
        for line in warnings_for(repos, listed):
            print("::warning::%s" % line, file=sys.stderr)
    return 0
'''
new = '''    try:
        repos = contract_repos(args.contract)
        excluded = excluded_repos(args.contract)
        overlap = sorted(set(repos) & set(excluded))
        if overlap:
            raise ValueError(
                "%s lists %s in both `repos` and `excluded`." % (args.contract, ", ".join(overlap))
            )
    except (OSError, ValueError) as error:
        print("::error::%s" % error, file=sys.stderr)
        return 2

    for name in repos:
        print(name)

    for owner in sorted({name.split("/")[0] for name in repos}):
        try:
            listed = public_repos(owner, opener=opener)
        except Exception as error:  # a network error must not stop the check
            print(
                "::warning::Could not list the public repositories of %s: %s. "
                "The contract list is used." % (owner, error),
                file=sys.stderr,
            )
            continue
        for line in notices_for(listed, excluded):
            print("::notice::%s" % line, file=sys.stderr)
        for line in warnings_for(repos, listed, excluded):
            print("::warning::%s" % line, file=sys.stderr)
    return 0
'''
sub("scripts/repo_list.py", old, new)

# 4. contract/README.md
old = '''## Add a repo

1. Add its `owner/name` to `uptime/repos.txt`, so the audit clones it.
2. Add the same name to `repos` in `contract/contract.json` with `role` and
   `needs`. Leave a `note` when the repo is special.
3. Run `python3 scripts/contract.py check`. It fails while the two lists
   disagree.
'''
new = '''## Documented exclusions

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
'''
sub("contract/README.md", old, new)

# 5. tests/test_repo_list.py
sub(
    "tests/test_repo_list.py",
    '''    def write(self, repos):
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"schema_version": 1, "repos": repos}, handle)''',
    '''    def write(self, repos, excluded=None):
        data = {"schema_version": 1, "repos": repos}
        if excluded is not None:
            data["excluded"] = excluded
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)''',
)
sub(
    "tests/test_repo_list.py",
    "    def test_warns_about_a_contract_repo_github_does_not_show(self):",
    '''    def test_a_documented_exclusion_is_a_notice_not_a_warning(self):
        self.write(
            {"a/A": {}},
            {"c/C": {"reason": "no workflow files", "follow_up": "add a workflow then list it"}},
        )
        code, lines, err = self.run_list(answer(["a/A", "c/C"]))
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["a/A"])
        self.assertNotIn("::warning::", err)
        self.assertIn("::notice::", err)
        self.assertIn("no workflow files", err)
        self.assertIn("add a workflow then list it", err)

    def test_an_exclusion_needs_a_reason_and_a_follow_up(self):
        self.write({"a/A": {}}, {"c/C": {"reason": "no workflow files"}})
        code, lines, err = self.run_list(answer(["a/A", "c/C"]))
        self.assertEqual(code, 2)
        self.assertEqual(lines, [])
        self.assertIn("follow_up", err)

    def test_a_repo_cannot_be_listed_and_excluded(self):
        self.write({"a/A": {}}, {"a/A": {"reason": "why", "follow_up": "when"}})
        code, lines, err = self.run_list(answer(["a/A"]))
        self.assertEqual(code, 2)
        self.assertEqual(lines, [])
        self.assertIn("both", err)

    def test_warns_about_a_contract_repo_github_does_not_show(self):''',
)
sub(
    "tests/test_repo_list.py",
    '''        self.assertEqual(len(repos), 18)
        self.assertIn("KingVacua/pre-push-audit", repos)
        self.assertIn("KingVacua/apollyon-core", repos)''',
    '''        self.assertEqual(len(repos), 18)
        self.assertIn("KingVacua/pre-push-audit", repos)
        self.assertIn("KingVacua/apollyon-core", repos)
        excluded = repo_list.excluded_repos(SHIPPED)
        self.assertEqual(
            sorted(excluded),
            ["KingVacua/kalshi-trading-bot", "KingVacua/perplexity-mcp-tools"],
        )
        for name, spec in excluded.items():
            self.assertTrue(spec["reason"], name)
            self.assertTrue(spec["follow_up"], name)
            self.assertNotIn(name, repos)''',
)

# 6. tests/test_contract.py
sub(
    "tests/test_contract.py",
    "    def test_an_unknown_need_reference_is_a_problem(self):",
    '''    def test_a_documented_exclusion_needs_a_reason_and_follow_up(self):
        broken = json.loads(json.dumps(hub.load(self.contract_path)))
        broken["excluded"] = {"KingVacua/new-repo": {"reason": "not covered yet"}}
        self.save(broken)
        problems = hub.check(self.contract_path)
        self.assertTrue(any("follow_up" in problem for problem in problems))

    def test_a_repo_cannot_be_listed_and_excluded(self):
        broken = json.loads(json.dumps(hub.load(self.contract_path)))
        name = next(iter(broken["repos"]))
        broken["excluded"] = {name: {"reason": "why", "follow_up": "when"}}
        self.save(broken)
        problems = hub.check(self.contract_path)
        self.assertTrue(any("both" in problem for problem in problems))

    def test_an_unknown_need_reference_is_a_problem(self):''',
)

# 7. plans/knowledge/ci-causes.md
anchor = '''Guard: manual - `.github/workflows/permissions-audit.yml` runs the ratchet weekly and on pull requests to this repository; `tests/test_permissions_audit.py` locks snapshot write, new-finding failure, other-repo isolation and missing-snapshot failure.

Status: closed.
'''
entry = '''
## 2026-12-30 - public repositories outside the contract had no documented exclusion (K-178) - pre-push-audit

Seen: 2026-12-30, in `KingVacua/pre-push-audit` main run `52861986147`, workflow `workflow checker`, step `Check every repository`.

Symptom: the workflow checker printed two `::warning::` annotations saying `KingVacua/perplexity-mcp-tools` and `KingVacua/kalshi-trading-bot` are public on GitHub but not in the contract, and the run failed at the same step. The two warnings were not the failure cause: the run summary showed `Findings: 1`, the existing `KingVacua/vacua-site/.github/workflows/ci.yml:801: P3 pip requirement pip-audit has no version` finding. There was no documented way to record why a public repository stays outside the contract, so every run repeated the warnings and the gap was not written down with an owner follow-up.

Cause (K-178): `contract/contract.json` had only `repos`, and `scripts/repo_list.py` warned about every public non-fork non-archived repository not in that list. Covering `KingVacua/perplexity-mcp-tools` would fail P9 and P24 because it has no workflow files (0 workflows; 0 permissions findings), so it needs a new workflow in that repository first. Covering `KingVacua/kalshi-trading-bot` would open a large repair in that repository: 3 workflows, 57 `check_all.py` findings in a local run (P2, P3, P9, P13, P17, P25, P37, P45, P60, P73, P78, P83; the checker skips P25 for other repositories, leaving 51), 6 P24 pin findings, and 3 permissions-audit `unused write` findings for top-level `actions: write`. This change is limited to `KingVacua/pre-push-audit`, so neither repository can be added to `repos` without editing another repository or weakening a check. `KingVacua/vacua-site` is in the contract and its P3 pin stays queued for the site chat; it must not be touched here.

Evidence: `python3 scripts/repo_list.py --contract contract/contract.json` returned exit 0 and exactly those two warnings; the run log for `52861986147` showed `- Repositories checked: 18`, `- Findings: 1`, rule `P3`, and the vacua-site line, then `Process completed with exit code 1`. A local `permissions_audit.py` scan of the two checkouts gave `Perplexity-mcp-tools: 0 workflows across 1 repos; 0 findings` and `kalshi-trading-bot: 3 workflows across 1 repos; 3 findings: 0 no block, 0 write-all, 3 unused write, 0 widened job, 0 untrusted checkout`. Local `check_all.py --skip-p26` scans gave 2 findings for perplexity-mcp-tools (P25 and P9) and 57 for kalshi-trading-bot; `check_action_pin_agreement.py` gave 1 P24 finding for perplexity-mcp-tools and 6 P24 findings for kalshi-trading-bot. After the evidence was collected, the authenticated GitHub API showed `KingVacua/kalshi-trading-bot` as private (and `archived: false`), so `scripts/repo_list.py` now prints a notice only for the still-public `KingVacua/perplexity-mcp-tools`; the contract keeps both documented exclusions so a return to public visibility cannot slip back into an unrecorded warning.

Fixed by: added a top-level `excluded` object to `contract/contract.json` with one documented entry for each repository: `KingVacua/kalshi-trading-bot` and `KingVacua/perplexity-mcp-tools`, each with a `reason` and a `follow_up` note. `scripts/contract_model.py` now rejects an excluded entry without a non-empty `reason` and `follow_up`, and rejects a repository listed in both `repos` and `excluded`. `scripts/repo_list.py` reads documented exclusions, prints one `::notice::` with the reason and follow-up for each still-public excluded repository, and does not raise the `::warning::` for it; undocumented public repositories still warn. Added tests in `tests/test_repo_list.py` and `tests/test_contract.py` for the notice, missing follow-up, overlap, and the shipped two exclusions. Documented the rule in `contract/README.md`. Did not add either repository to `repos`, did not edit either repository, and did not touch `KingVacua/vacua-site`.

Did not work: adding either repository to `repos` and running the checker as-is. Perplexity-mcp-tools fails P9 (no workflow file) and P24 (no workflow files) until a workflow is added in that repository. Kalshi-trading-bot opens the large repair listed above (57 check_all findings and 6 P24 pin findings), which cannot be fixed from `KingVacua/pre-push-audit`. Silencing `repo_list.py` entirely would hide future undocumented public repositories, so only a named exclusion with a reason and follow-up removes the warning. Adding a skip for `KingVacua/vacua-site` or loosening P3 would weaken the checker and break the site-chat queue.

Prevention (K-178): when `scripts/repo_list.py` warns about a public repository that is not in `contract/contract.json`, first count its workflows and run `check_all.py`, `check_action_pin_agreement.py` and `permissions_audit.py` on a read-only clone. If covering it is cheap and the owning repository can be changed, add it to `repos` with its needs; otherwise add it under top-level `excluded` with a concrete `reason` and a `follow_up`, run `python3 scripts/contract.py check`, and leave the warning code in place for every repository that has no documented entry. Remove an exclusion only after its follow-up is done. Read the run summary's `Findings:` list before blaming a `::warning::` annotation for a failed checker step.

Guard: manual - `scripts/repo_list.py` reads the documented `excluded` map from `contract/contract.json`; `contract.py check` rejects a missing reason or follow-up, and `tests/test_repo_list.py` and `tests/test_contract.py` lock the notice and validation. System check: no automated guard beyond the contract validation and tests; the two excluded repositories stay visible in the contract with their follow-up notes.

Status: closed.
'''
sub("plans/knowledge/ci-causes.md", anchor, anchor + entry)

import subprocess
subprocess.run(["python3", "scripts/make_runbook.py"], check=True)
subprocess.run(["python3", "scripts/knowledge_check.py", "--write-report"], check=True)
print("exclusions patch applied")
