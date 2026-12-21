# Shared-file drift audit - 2026-12-21

Canonical source: `KingVacua/pre-push-audit` branch `main`, table `config/shared-files.json` (10 shared entries).
Each file below exists on branch `main` in that repository. `exact` entries compare byte for byte with the canonical file. `self-check.yml` uses the table `render` comparison: the canonical `scripts/self_check.py` template renders the expected bytes for that repository.

Diff size is the number of added plus removed lines in a unified diff against the canonical bytes, with the canonical byte difference in parentheses. A `missing` row means the table lists the carrier for that repository but the file is absent. Skipped repositories are scanned for the table only; their files were not changed.

Summary: 18 repositories scanned; 94 existing carrier copies checked; 92 match; 2 drift; 0 missing from repositories listed in the table. The drift is 2 copies of one file, `scripts/check_workflows.py`, in 2 repositories.

| Repo | File | Status | Diff size |
| --- | --- | --- | --- |
| `KingVacua/ApollyonCore` | `.pre-push-audit.conf.example` | match | 0 lines (0 bytes) |
| `KingVacua/ApollyonCore` | `hooks/pre-push-audit.sh` | match | 0 lines (0 bytes) |
| `KingVacua/ApollyonCore` | `install.sh` | match | 0 lines (0 bytes) |
| `KingVacua/Helios` | `.pre-push-audit.conf.example` | match | 0 lines (0 bytes) |
| `KingVacua/Helios` | `hooks/pre-push-audit.sh` | match | 0 lines (0 bytes) |
| `KingVacua/Helios` | `install.sh` | match | 0 lines (0 bytes) |
| `KingVacua/Orca` | `.github/self-check/check_template.py` | match | 0 lines (0 bytes) |
| `KingVacua/Orca` | `.github/self-check/heal_missed_schedules.py` | match | 0 lines (0 bytes) |
| `KingVacua/Orca` | `.github/self-check/self_check.py` | match | 0 lines (0 bytes) |
| `KingVacua/Orca` | `.github/workflows/heal-schedules.yml` | match | 0 lines (0 bytes) |
| `KingVacua/Orca` | `.github/workflows/self-check-template.yml` | match | 0 lines (0 bytes) |
| `KingVacua/Orca` | `.github/workflows/self-check.yml` | match | 0 lines (0 bytes; render) |
| `KingVacua/Orca` | `.pre-push-audit.conf.example` | match | 0 lines (0 bytes) |
| `KingVacua/Orca` | `hooks/pre-push-audit.sh` | match | 0 lines (0 bytes) |
| `KingVacua/Orca` | `install.sh` | match | 0 lines (0 bytes) |
| `KingVacua/StepOne` | `.pre-push-audit.conf.example` | match | 0 lines (0 bytes) |
| `KingVacua/StepOne` | `hooks/pre-push-audit.sh` | match | 0 lines (0 bytes) |
| `KingVacua/StepOne` | `install.sh` | match | 0 lines (0 bytes) |
| `KingVacua/StepOne` | `scripts/check_workflows.py` | match | 0 lines (0 bytes) |
| `KingVacua/Stocks-Financial` | `.github/self-check/heal_missed_schedules.py` | match | 0 lines (0 bytes) |
| `KingVacua/Stocks-Financial` | `.github/self-check/self_check.py` | match | 0 lines (0 bytes) |
| `KingVacua/Stocks-Financial` | `.github/workflows/heal-schedules.yml` | match | 0 lines (0 bytes) |
| `KingVacua/Stocks-Financial` | `.github/workflows/self-check.yml` | match | 0 lines (0 bytes; render) |
| `KingVacua/Stocks-Financial` | `.pre-push-audit.conf.example` | match | 0 lines (0 bytes) |
| `KingVacua/Stocks-Financial` | `hooks/pre-push-audit.sh` | match | 0 lines (0 bytes) |
| `KingVacua/Stocks-Financial` | `install.sh` | match | 0 lines (0 bytes) |
| `KingVacua/VacuaInterval` | `.github/self-check/check_template.py` | match | 0 lines (0 bytes) |
| `KingVacua/VacuaInterval` | `.github/self-check/heal_missed_schedules.py` | match | 0 lines (0 bytes) |
| `KingVacua/VacuaInterval` | `.github/self-check/self_check.py` | match | 0 lines (0 bytes) |
| `KingVacua/VacuaInterval` | `.github/workflows/heal-schedules.yml` | match | 0 lines (0 bytes) |
| `KingVacua/VacuaInterval` | `.github/workflows/self-check-template.yml` | match | 0 lines (0 bytes) |
| `KingVacua/VacuaInterval` | `.github/workflows/self-check.yml` | match | 0 lines (0 bytes; render) |
| `KingVacua/VacuaInterval` | `.pre-push-audit.conf.example` | match | 0 lines (0 bytes) |
| `KingVacua/VacuaInterval` | `hooks/pre-push-audit.sh` | match | 0 lines (0 bytes) |
| `KingVacua/VacuaInterval` | `install.sh` | match | 0 lines (0 bytes) |
| `KingVacua/VacuaInterval-Canon` | `.github/self-check/heal_missed_schedules.py` | match | 0 lines (0 bytes) |
| `KingVacua/VacuaInterval-Canon` | `.github/self-check/self_check.py` | match | 0 lines (0 bytes) |
| `KingVacua/VacuaInterval-Canon` | `.github/workflows/heal-schedules.yml` | match | 0 lines (0 bytes) |
| `KingVacua/VacuaInterval-Canon` | `.github/workflows/self-check.yml` | match | 0 lines (0 bytes; render) |
| `KingVacua/VacuaInterval-Canon` | `.pre-push-audit.conf.example` | match | 0 lines (0 bytes) |
| `KingVacua/VacuaInterval-Canon` | `hooks/pre-push-audit.sh` | match | 0 lines (0 bytes) |
| `KingVacua/VacuaInterval-Canon` | `install.sh` | match | 0 lines (0 bytes) |
| `KingVacua/VacuaInterval-GraphicNovel` | `.pre-push-audit.conf.example` | match (skipped) | 0 lines (0 bytes) |
| `KingVacua/VacuaInterval-GraphicNovel` | `hooks/pre-push-audit.sh` | match (skipped) | 0 lines (0 bytes) |
| `KingVacua/VacuaInterval-GraphicNovel` | `install.sh` | match (skipped) | 0 lines (0 bytes) |
| `KingVacua/VacuaInterval-RiftWardens` | `.pre-push-audit.conf.example` | match (skipped) | 0 lines (0 bytes) |
| `KingVacua/VacuaInterval-RiftWardens` | `hooks/pre-push-audit.sh` | match (skipped) | 0 lines (0 bytes) |
| `KingVacua/VacuaInterval-RiftWardens` | `install.sh` | match (skipped) | 0 lines (0 bytes) |
| `KingVacua/apollyon-core` | `.pre-push-audit.conf.example` | match | 0 lines (0 bytes) |
| `KingVacua/apollyon-core` | `hooks/pre-push-audit.sh` | match | 0 lines (0 bytes) |
| `KingVacua/apollyon-core` | `install.sh` | match | 0 lines (0 bytes) |
| `KingVacua/automations` | `.github/self-check/check_template.py` | match | 0 lines (0 bytes) |
| `KingVacua/automations` | `.github/self-check/heal_missed_schedules.py` | match | 0 lines (0 bytes) |
| `KingVacua/automations` | `.github/self-check/self_check.py` | match | 0 lines (0 bytes) |
| `KingVacua/automations` | `.github/workflows/heal-schedules.yml` | match | 0 lines (0 bytes) |
| `KingVacua/automations` | `.github/workflows/self-check-template.yml` | match | 0 lines (0 bytes) |
| `KingVacua/automations` | `.github/workflows/self-check.yml` | match | 0 lines (0 bytes; render) |
| `KingVacua/automations` | `.pre-push-audit.conf.example` | match | 0 lines (0 bytes) |
| `KingVacua/automations` | `hooks/pre-push-audit.sh` | match | 0 lines (0 bytes) |
| `KingVacua/automations` | `install.sh` | match | 0 lines (0 bytes) |
| `KingVacua/db-hygiene-audit` | `.pre-push-audit.conf.example` | match | 0 lines (0 bytes) |
| `KingVacua/db-hygiene-audit` | `hooks/pre-push-audit.sh` | match | 0 lines (0 bytes) |
| `KingVacua/db-hygiene-audit` | `install.sh` | match | 0 lines (0 bytes) |
| `KingVacua/my-device` | `.pre-push-audit.conf.example` | match | 0 lines (0 bytes) |
| `KingVacua/my-device` | `hooks/pre-push-audit.sh` | match | 0 lines (0 bytes) |
| `KingVacua/my-device` | `install.sh` | match | 0 lines (0 bytes) |
| `KingVacua/my-device` | `scripts/check_workflows.py` | drift | 1377 lines changed (36464 bytes shorter) |
| `KingVacua/pre-push-audit` | `.github/self-check/check_template.py` | match | 0 lines (0 bytes) |
| `KingVacua/pre-push-audit` | `.github/self-check/heal_missed_schedules.py` | match | 0 lines (0 bytes) |
| `KingVacua/pre-push-audit` | `.github/self-check/self_check.py` | match | 0 lines (0 bytes) |
| `KingVacua/pre-push-audit` | `.github/workflows/heal-schedules.yml` | match | 0 lines (0 bytes) |
| `KingVacua/pre-push-audit` | `.github/workflows/self-check-template.yml` | match | 0 lines (0 bytes) |
| `KingVacua/pre-push-audit` | `.github/workflows/self-check.yml` | match | 0 lines (0 bytes; render) |
| `KingVacua/pre-push-audit` | `.pre-push-audit.conf.example` | match | 0 lines (0 bytes) |
| `KingVacua/pre-push-audit` | `hooks/pre-push-audit.sh` | match | 0 lines (0 bytes) |
| `KingVacua/pre-push-audit` | `install.sh` | match | 0 lines (0 bytes) |
| `KingVacua/pre-push-audit` | `scripts/check_workflows.py` | match | 0 lines (0 bytes) |
| `KingVacua/vacua-bridge` | `.github/self-check/heal_missed_schedules.py` | match | 0 lines (0 bytes) |
| `KingVacua/vacua-bridge` | `.github/self-check/self_check.py` | match | 0 lines (0 bytes) |
| `KingVacua/vacua-bridge` | `.github/workflows/heal-schedules.yml` | match | 0 lines (0 bytes) |
| `KingVacua/vacua-bridge` | `.github/workflows/self-check.yml` | match | 0 lines (0 bytes; render) |
| `KingVacua/vacua-bridge` | `.pre-push-audit.conf.example` | match | 0 lines (0 bytes) |
| `KingVacua/vacua-bridge` | `hooks/pre-push-audit.sh` | match | 0 lines (0 bytes) |
| `KingVacua/vacua-bridge` | `install.sh` | match | 0 lines (0 bytes) |
| `KingVacua/vacua-inbox` | `.pre-push-audit.conf.example` | match | 0 lines (0 bytes) |
| `KingVacua/vacua-inbox` | `hooks/pre-push-audit.sh` | match | 0 lines (0 bytes) |
| `KingVacua/vacua-inbox` | `install.sh` | match | 0 lines (0 bytes) |
| `KingVacua/vacua-inbox` | `scripts/check_workflows.py` | drift | 1241 lines changed (39852 bytes shorter) |
| `KingVacua/vacua-prompt-library` | `.pre-push-audit.conf.example` | match | 0 lines (0 bytes) |
| `KingVacua/vacua-prompt-library` | `hooks/pre-push-audit.sh` | match | 0 lines (0 bytes) |
| `KingVacua/vacua-prompt-library` | `install.sh` | match | 0 lines (0 bytes) |
| `KingVacua/vacua-site` | `.pre-push-audit.conf.example` | match | 0 lines (0 bytes) |
| `KingVacua/vacua-site` | `hooks/pre-push-audit.sh` | match | 0 lines (0 bytes) |
| `KingVacua/vacua-site` | `install.sh` | match | 0 lines (0 bytes) |

Skipped repositories for this audit: `KingVacua/VacuaInterval-RiftWardens` and `KingVacua/VacuaInterval-GraphicNovel`. Their carried files are listed above and left alone.
