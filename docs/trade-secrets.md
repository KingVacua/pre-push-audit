# Trade secret register

Private and confidential. Owner: Jermont Arthur Powell.

This is the plain list of what must never appear in a customer report
(`customer.md`), a public page, a log, an issue, an error message or a public
doc. These items may stay only in the private map (`private.json`), the private
audit trail (`audit.jsonl`) and the protected source. The tests read
`config/trade-secrets.json` as the exact machine list for this register.

| ID | What must never appear | Registered strings | How it is kept private |
| --- | --- | --- | --- |
| `defusion-map` | Intelligent defusion map: hostile kinds, labels, neutralisation markers and quarantine paths | `HOSTILE_KINDS`, `KIND_LEVELS`, `KIND_LABELS`, `defuse_checkout`, `.HOSTILE`, `quarantine/`, `NEUTRALISED_HOSTILE_STRING`, `QUARANTINED.txt` | The full map stays in `private.json`; `customer.md` shows only a hostile level and never a path, marker or chain. |
| `detection-rules` | Detection rules: pattern tables, trusted dependency and action lists, spoof checks and subtypes | `INJECTED_PATTERNS`, `HOSTILE_STRING_PATTERNS`, `RUNAWAY_PATTERNS`, `TRUSTED_DEPENDENCIES`, `TRUSTED_ACTIONS`, `TRUSTED_SCOPES`, `_too_close`, `edit_distance`, `pipe-to-shell`, `eval-download`, `base64-pipe-shell`, `command-injection`, `script-tag`, `fork-bomb`, `name_spoof`, `version_spoof`, `scope_spoof`, `ref_spoof` | The scanner reads the rules in private; `customer.md` never prints subtype, pattern, recipe or evidence. |
| `check-names` | Check names: internal room steps, audit helpers and step environment | `inventory_step`, `defusion_step`, `workflow_audit`, `dependency_audit`, `build_test`, `pip_audit_command`, `run_limited_command`, `_step_env` | Internal check names stay in the private map and private audit; `customer.md` lists only visible findings, not checks or steps. |
| `scoring` | Scoring: selection helper, finding helper and weights | `select_front`, `make_finding`, `weight = 900`, `weight = 800`, `weight=1000`, `weight=100` | Weights and front selection stay in private code and `private.json`; `customer.md` prints no count, weight or score. |
| `thresholds` | Thresholds: wall, step, scan and inventory limits | `DEFAULT_WALL_SECONDS`, `DEFAULT_STEP_SECONDS`, `clock.timeout_for`, `MAX_SCAN_BYTES`, `MAX_SCAN_FILES`, `MAX_INVENTORY_FILES`, `DEFAULT_ALLOWLIST_PATH` | Exact limits stay in private code and settings; a customer report gets the plain result only, not threshold values. |
| `allowlist` | Allowlist: internal allowlist reader, check and keys | `allowed_repositories`, `allowlist_path`, `load_allowlist`, `check_repository_allowed` | The allowlist is read only inside the room; refusal messages and reports never print allowlist entries or internal allowlist keys. |

## Rules for each entry

- Keep the list above out of every customer report, public page, log excerpt,
  issue, error message and public document.
- Do not copy the defusion map, detection rules, check names, scoring,
  thresholds or allowlist into a new public file.
- If a new method, check, weight, threshold or allowlist detail is added, add
  its registered string here and in `config/trade-secrets.json`, and run
  `python3 -m unittest discover -s tests -p 'test_product_protections.py'`.
- `tests/test_product_protections.py` fails when a registered string appears in
  `README.md`, any public doc under `docs/` (except this register itself), or a
  generated `customer.md`.
