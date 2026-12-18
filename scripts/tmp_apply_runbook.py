#!/usr/bin/env python3
import subprocess
from pathlib import Path

PATH = Path("docs/SERVICE-RUNBOOK.md")
NEEDLE = "- Customer onboarding rehearsal:"
LINE = "- Lifecycle rehearsal: run `python3 scripts/lifecycle_rehearsal.py --month 2026-12` to walk one fake customer through the whole self-run money lifecycle offline in one temporary folder with fake GitHub clients. It starts from the exact service-request payload shape and the pinned site fixture, runs `add_customer_from_request`, `first_report`, `new_customer_issue`, the repeat request, `customers_watch`, `owner_dues`, `money_summary`, `record_payment`, the next-month rollover and `cancel_customer`, and prints one plain line for each stage with pass or the exact gap. It checks the customer folder, state, first report and one new-customer issue, the no-op repeat, the monthly report and mail body, the dues and summary facts with the customer listed once at `MONTHLY_PRICE` and the standing due before payment, the payment ledger with matching paid totals and a refused duplicate payment, the next month due again with earlier months kept, and cancellation stopping dues, summary and watch reports from the stop month while earlier months stay. It sends no mail, opens no real issue, takes no payment, calls no GitHub API and writes nothing outside the temporary folder. Use `--keep` to leave the temporary folder and print its path. The workflow checker runs its tests on every change, so a break between stages fails the checker.\n"

text = PATH.read_text(encoding="utf-8")
if LINE.strip() in text:
    print("already present")
    raise SystemExit(0)
if NEEDLE not in text:
    raise SystemExit("needle missing")
PATH.write_text(text.replace(NEEDLE, LINE + NEEDLE, 1), encoding="utf-8")
subprocess.run(["git", "config", "user.name", "github-actions[bot]"], check=True)
subprocess.run(["git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com"], check=True)
subprocess.run(["git", "add", str(PATH)], check=True)
subprocess.run(["git", "commit", "-m", "Document lifecycle rehearsal command"], check=True)
subprocess.run(["git", "push", "origin", "HEAD:feat/lifecycle-rehearsal"], check=True)
