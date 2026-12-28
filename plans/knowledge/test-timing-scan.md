# Test-timing scan (P58), 2026-12-27

Rule P58 in `scripts/check_test_timing.py` scans Python test files under `tests/`
and GDScript test files under `tests/` and `game/tests/` for raw sleeps and
wall-clock measurements.

## Command

```sh
python3 scripts/check_test_timing.py --all-repos --contract contract/contract.json --clones /tmp/p58clones --scan-config config/test-timing-scan.json --json
```

The scan was read-only: no other repository was edited. It checked 17 contract
repositories and skipped the one named exclusion in `config/test-timing-scan.json`:
`KingVacua/VacuaInterval-RiftWardens` (its owner chat is still clearing
`game/tests/load_check.gd`; the entry comes out when RiftWardens passes
`check_test_timing.py`).

## Result

- Repositories checked: 17
- Repositories excluded: 1
- P58 findings: 113
- Repositories with P58 findings: 5

| Repository | Status | P58 findings |
| --- | --- | ---: |
| KingVacua/ApollyonCore | ok | 9 |
| KingVacua/Helios | ok | 8 |
| KingVacua/Orca | ok | 7 |
| KingVacua/StepOne | ok | 0 |
| KingVacua/Stocks-Financial | ok | 0 |
| KingVacua/VacuaInterval | ok | 0 |
| KingVacua/VacuaInterval-Canon | ok | 0 |
| KingVacua/VacuaInterval-GraphicNovel | ok | 34 |
| KingVacua/VacuaInterval-RiftWardens | excluded | 0 |
| KingVacua/apollyon-core | ok | 0 |
| KingVacua/automations | ok | 0 |
| KingVacua/db-hygiene-audit | ok | 0 |
| KingVacua/my-device | ok | 0 |
| KingVacua/pre-push-audit | ok | 0 |
| KingVacua/vacua-bridge | ok | 0 |
| KingVacua/vacua-inbox | ok | 0 |
| KingVacua/vacua-prompt-library | ok | 0 |
| KingVacua/vacua-site | ok | 55 |

The existing P58 findings are reported by the weekly all-repo audit and are
not changed by this scan. RiftWardens is the only excluded repository.
