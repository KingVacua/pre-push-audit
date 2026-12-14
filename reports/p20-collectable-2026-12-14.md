# Rule P20: a test the runner would skip

Date: 2026-12-14. Rule file: `scripts/collect_rules.py`, run by
`scripts/check_all.py` with rules P1 to P19. Tests: `tests/test_collect_rules.py`,
12 tests. The suite went from 137 tests to 150 when this branch took in `main`.

## What the rule does

P20 walks the checkout and reads every Python file the runner may read for
tests: a file named `test_*.py`, `*_test.py` or `*_tests.py`, and every file in
a `tests/` or `test/` folder. Installed packages, caches, build output and the
checker's own `clones/` folder are skipped.

It reports a class that holds `test*` methods when the runner would collect none
of them:

- the class name does not start with `Test`, and
- it is not a `unittest.TestCase`, and
- its base class is not imported from another file.

It also reports a class that starts with `Test` but defines `__init__`: pytest
skips such a class, and it is no `unittest.TestCase`. And it reports a `test*`
function in a file the runner never imports, such as `tests/helpers.py`.

A base class from another file is trusted. The rule cannot see that file's
parents, so it stays quiet instead of guessing. This is the same choice the
guard in `tests/test_collectable.py` makes, and it is why P20 reports nothing on
the 18 repos today: `ContractSchemaTest`, `P1Test`, `P11Test` and the rest take
their base from `contract_fixture.py` or from the top of their own test file.

P20 lives in its own file because it reads Python test files, not workflow YAML.
`check_all.py` runs it with the other rules, so the nightly check and the Monday
audit both cover it.

## Proof that the rule sees a real one

On a copy of `pre-push-audit`, `class P1Test(WorkflowTest):` became
`class P1Test:`. The rule reported:

```
KingVacua/pre-push-audit/tests/test_check_workflows.py:103: P20 the class P1Test holds tests the runner never runs. ...
```

On a copy of `VacuaInterval-RiftWardens`, `class TestRule:` became
`class RuleTest:`. The rule reported:

```
KingVacua/VacuaInterval-RiftWardens/tests/test_progression.py:52: P20 the class RuleTest holds tests the runner never runs. ...
```

Each message names the file, the line, the class and the count of test methods.

## Scan of the 18 repos

Every repo is a fresh clone of `origin/main` on 2026-12-14.
`python3 scripts/check_all.py <clone> --repo-name KingVacua/<repo>` reports
0 findings in 18 repos: no P1 to P19 finding, and no P20 finding.

## What P20 does not catch

- A test class whose base comes from another file that is not a `TestCase`. The
  rule trusts the base, so a wrong base there stays quiet. `tests/test_collectable.py`
  in this repo and in `VacuaInterval-RiftWardens` has the same limit.
- A test file that does not parse. The rule skips it, and the suite fails on it
  when it runs, so the mistake is still loud.
- A repo that sets `python_classes` to something other than `Test*`. No
  KingVacua repo does: only `testpaths` is set, in `Orca`, `Stocks-Financial`,
  `ApollyonCore` and `VacuaInterval`.

## The local guard stays

`tests/test_collectable.py` is not removed. It runs with the suite on every
push and fails at once, while P20 reports on the nightly run and on the Monday
audit. One check is local, the other covers every repo; neither replaces the
other. No new copy of the guard was added to any repo.
