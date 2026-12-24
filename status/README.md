# Status snapshots

`main` is protected, so a token push cannot update snapshots there. The self-check and uptime workflows write snapshots to the unprotected `status` branch, never to `main`:

- [status/health.json](https://raw.githubusercontent.com/KingVacua/pre-push-audit/status/status/health.json)
- [status/heal.json](https://raw.githubusercontent.com/KingVacua/pre-push-audit/status/status/heal.json)
- [status/health-report.json](https://raw.githubusercontent.com/KingVacua/pre-push-audit/status/status/health-report.json)
