# Workflow liveness survey — 2026-12-31

Read-only survey with `scripts/check_workflow_liveness.py` (rule P118 / K-197)
from `KingVacua/pre-push-audit` main `1349977`. No file in any other
repository was edited.

Command used for each repository checkout:

```sh
python3 scripts/check_workflow_liveness.py <checkout> \
  --repo-name KingVacua/<repo> --check --now 2026-12-31T18:30:00Z
```

The raw checker output for each repository is saved as `<repo>.txt` in this
directory. Every repository reported `0 findings` and no warnings, so there
were no files or fault classes to classify as a real dead workflow or a false
positive. The 15 requested repositories contain 120 workflow files in total.

## Repository results

| Repository | Main commit | Workflow files read | File | Fault class | Classification | Smallest change needed |
| --- | --- | ---: | --- | --- | --- | --- |
| `KingVacua/vacua-site` | `892ae0995763` | 20 | none | none | no finding | none |
| `KingVacua/VacuaInterval-RiftWardens` | `b29c280e8162` | 4 | none | none | no finding | none |
| `KingVacua/VacuaInterval-GraphicNovel` | `6fdd9cc7e28c` | 7 | none | none | no finding | none |
| `KingVacua/VacuaInterval-Canon` | `063ea56cd78d` | 8 | none | none | no finding | none |
| `KingVacua/automations` | `30b4cf87657e` | 9 | none | none | no finding | none |
| `KingVacua/Orca` | `d68411ae4ef7` | 8 | none | none | no finding | none |
| `KingVacua/vacua-bridge` | `713860ecb918` | 6 | none | none | no finding | none |
| `KingVacua/apollyon-core` | `29b6b954f0ce` | 2 | none | none | no finding | none |
| `KingVacua/ApollyonCore` | `9101fff7efbe` | 3 | none | none | no finding | none |
| `KingVacua/Helios` | `3a25168ba174` | 2 | none | none | no finding | none |
| `KingVacua/my-device` | `b3535ee19377` | 3 | none | none | no finding | none |
| `KingVacua/StepOne` | `c3d747f32e14` | 2 | none | none | no finding | none |
| `KingVacua/vacua-inbox` | `93c9a9e9e499` | 3 | none | none | no finding | none |
| `KingVacua/vacua-prompt-library` | `f9e31c09b62b` | 4 | none | none | no finding | none |
| `KingVacua/VacuaInterval` | `f60f1cdacbeb` | 39 | none | none | no finding | none |
| `KingVacua/pre-push-audit` (own repo) | `1349977c21dc` | 32 | none | none | no finding | none |

## Real findings in other repositories

None. No other repository needs a change from this survey.

## False positives

None remain in this survey. The earlier false positive on a legal bare
`workflow_call:` trigger (three findings in `KingVacua/VacuaInterval`) was
fixed in PR #336. This change adds that legal pattern as fixture
`tests/fixtures/workflow_liveness/workflow_call_empty_trigger/`, keeps the
regression test, and records the cause and prevention rule as K-198.

## Checker output on pre-push-audit

Main `1349977` reads 32 workflow files and reports `0 findings` and no
warnings. The raw output is saved as `pre-push-audit.txt`.
