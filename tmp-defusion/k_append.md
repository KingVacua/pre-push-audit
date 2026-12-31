## 2026-12-31 - sandbox ran build and test on hostile content with no defusion step (K-183) - pre-push-audit

Seen: 2026-12-31

Symptom: the customer sandbox room ran its workflow audit, dependency audit and Python build and test directly on the customer checkout. A hostile workflow script, look-alike dependency, hostile config string, runaway job, bundled browser extension or tampered action had no fixed detector, no containment record, no neutralisation in a copy, and no split between private chain evidence and a level-only customer report.

Cause (K-183): the first room kept the customer checkout read-only by convention but still passed that same checkout to later checks and had no hostile-finding class. It also printed ordinary finding fields for every item, so a hostile item could reveal its path and recipe to the customer report.

Evidence: before this change there was no `scripts/intelligent_defusion.py` and no hostile-kind test. The new tests cover one or more cases for all six fixed kinds, a full room run where a hostile `setup.py` does not run its write canary, and a customer report that shows only `Hostile problem found at level medium` while the private map keeps the chain and evidence.

Fixed by: added `scripts/intelligent_defusion.py` with the fixed `HOSTILE_KINDS` list, static read-only detection, a containment record (stopped, sandbox copy only, network write cut, process tree cut), neutralisation in the copy only (quarantine to `.HOSTILE` plus marker, strip hostile lines, replace hostile strings), the chain of how the item got there and private evidence. Integrated it into `scripts/customer_sandbox.py` before any audit, build or test on the defused copy; the original checkout is digested before and after all steps. Private findings keep full chain and evidence; `render_customer_markdown` shows hostile items as level only with no path or recipe. Added `tests/test_intelligent_defusion.py` and updated `docs/customer-sandbox.md`.

Did not work: relying on a read-only convention did not stop later build and test steps from touching the checkout, and rendering ordinary finding fields would have leaked hostile paths and patterns into `customer.md`.

Guard: manual - `tests/test_intelligent_defusion.py` locks detection, containment, copy-only neutralisation, byte-identical checkout, no hostile execution and customer-report redaction; no P rule was added.

Prevention (K-183): keep hostile detection static and read-only, run it before any build or test, and give every detection one fixed kind from `HOSTILE_KINDS` with a detection method, containment record, copy-only neutralisation, chain and evidence. Never build or test the original customer checkout; digest it before and after all steps and fail the report if it changes. Keep full chain and evidence in `private.json` only; never print a hostile path, pattern, recipe or evidence in `customer.md`. Run `python3 -m unittest discover -s tests -p 'test_intelligent_defusion.py'` and `python3 scripts/check_all.py . --repo-name KingVacua/pre-push-audit --skip-p26` after changing defusion or the sandbox script.

Status: closed.

## 2026-12-31 - child browser steps could load extensions or a user profile (K-184) - pre-push-audit

Seen: 2026-12-31

Symptom: child steps in the sandbox room inherited the runner's normal home and browser configuration. A browser extension bundled in a scanned repository could be loaded and change a page opened by the room.

Cause (K-184): `_step_env` passed the parent environment without isolating the browser home, profile or extension switches.

Evidence: before this change there were no browser isolation keys or record in the room. The new defusion test checks `browser_isolation_record` returns no loaded extensions and no user profile, and that `browser_isolation_env` sets `SANDBOX_BROWSER_EXTENSIONS=none`, `SANDBOX_BROWSER_USER_PROFILE=none`, `--disable-extensions` in `CHROMIUM_FLAGS`, and an empty browser profile folder.

Fixed by: added `browser_isolation_env` and `browser_isolation_record` in `scripts/intelligent_defusion.py`, and `_step_env` now applies them to every child process. Each room gets a fresh empty home and empty browser profile, no extension folders and browser flags that disable extensions and component extensions. A bundled extension is also quarantined in the sandbox copy.

Did not work: relying on the runner's default browser profile or extension state was not safe; extension loading must be off and the profile must be empty.

Guard: manual - `tests/test_intelligent_defusion.py` checks the empty profile and extension env keys; no P rule was added.

Prevention (K-184): every child process in the sandbox room starts with a fresh empty home and empty browser profile, extension loading disabled and `--disable-extensions` in browser flags. Never inherit the runner's user profile or extension directories, and record browser isolation in the private map. Run the defusion tests after changing `_step_env` or browser isolation.

Status: closed.

## 2026-12-31 - temporary sandbox helper workflow remained after merge (K-185) - pre-push-audit

Seen: 2026-12-31

Symptom: `.github/workflows/__apply_sandbox.yml` stayed on `main` after PR #325 merged, even though its branch payload, proof runs and purpose were finished.

Cause (K-185): the pre-merge proof route added a temporary default-branch helper workflow so GitHub could dispatch proof runs before the new manual workflow existed on `main`. It was left behind as a no-op after merge.

Evidence: `git ls-tree -r --name-only HEAD .github/workflows` on `main` at `9e8bfce8` listed `.github/workflows/__apply_sandbox.yml`; its header said delete after merge.

Fixed by: deleted `.github/workflows/__apply_sandbox.yml` in this change and removed its wording from `docs/customer-sandbox.md`. `customer-sandbox.yml` remains manual only with its exemption. No other workflow was changed; the worker workflows are checked on the PR and newest main run.

Did not work: keeping a no-op helper on main adds an unnecessary workflow registration and hides the retired-name state.

Guard: P56

Prevention (K-185): delete a temporary proof helper workflow in the first change after its merge is done, remove its docs wording, and confirm the worker workflows still start on the PR and newest main run. Run `python3 scripts/check_workflow_names.py . --repo-name KingVacua/pre-push-audit` and `python3 scripts/check_all.py . --repo-name KingVacua/pre-push-audit --skip-p26` after deleting or adding a workflow file.

Status: closed.
