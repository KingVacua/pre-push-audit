# Time-fragility scan (P59), 2026-12-20

Rule P59 in `scripts/check_time_fragility.py` scans Python tests for a real
sleep (`time.sleep`, `sleep(` or `asyncio.sleep`) or a subprocess that can run
long inside a test whose step timeout is under the threshold (default 1
second), and for any test that sets one timeout for all steps while a step
sleeps.

## Command

```sh
python3 scripts/check_time_fragility.py --all-repos --contract contract/contract.json --json
```

The scan used `--clones /tmp/time-fragility-clones` with fresh shallow clones
of the 18 repositories in `contract/contract.json`. It was read-only: no other
repository was edited. The threshold was the default 1 second. The command
exited 0.

## Result

- Repositories checked: 18
- Repositories with clone or scan errors: 0
- Python test files scanned: 257
- P59 findings: 0
- Repositories with P59 findings: 0

| Repository | Head | Test files scanned | P59 findings |
| --- | --- | ---: | ---: |
| KingVacua/ApollyonCore | `3e019dd` | 12 | 0 |
| KingVacua/Helios | `f6778f9` | 3 | 0 |
| KingVacua/Orca | `fc204d5` | 8 | 0 |
| KingVacua/StepOne | `4197d50` | 2 | 0 |
| KingVacua/Stocks-Financial | `b435f26` | 4 | 0 |
| KingVacua/VacuaInterval | `044c6ba` | 0 | 0 |
| KingVacua/VacuaInterval-Canon | `00cecd9` | 13 | 0 |
| KingVacua/VacuaInterval-GraphicNovel | `7c6a941` | 36 | 0 |
| KingVacua/VacuaInterval-RiftWardens | `0dc92ec` | 11 | 0 |
| KingVacua/apollyon-core | `b55b81f` | 2 | 0 |
| KingVacua/automations | `6a7461c` | 1 | 0 |
| KingVacua/db-hygiene-audit | `5d0d101` | 1 | 0 |
| KingVacua/my-device | `7cbd435` | 2 | 0 |
| KingVacua/pre-push-audit | `cec7816` | 97 | 0 |
| KingVacua/vacua-bridge | `2f0fb2c` | 0 | 0 |
| KingVacua/vacua-inbox | `4a42926` | 2 | 0 |
| KingVacua/vacua-prompt-library | `cbcbca8` | 5 | 0 |
| KingVacua/vacua-site | `2bc3473` | 58 | 0 |

No repository had a P59 finding. This scan records the baseline for the class
of flake that caused K-75; future scans of the same command will show any new
tight-timeout sleep or shared timeout with a sleeping step.
