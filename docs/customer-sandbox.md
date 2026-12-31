# Customer code sandbox

The sandbox room runs one public repository at a pinned commit before we touch
it. The full map stays private; the customer sees only the front of the report.

## What the room does

1. Check the fixed repository allowlist in
   `config/customer-sandbox-allowlist.json`. Refuse a private repository or a
   repository that is not on the allowlist with one clear message. Then print
   that the room is starting.
2. Clone the public repository at a full 40-character commit into a fresh
   temporary folder. The room holds no write token.
3. Run intelligent defusion on the checkout before any build or test. It scans
   for six fixed hostile kinds: an injected script in a workflow or build file,
   a tampered or look-alike dependency (package name, scope or pinned version),
   a hostile string in config or data, a runaway job (infinite loop, huge output
   or fork bomb), a bundled browser extension or add-on, and a tampered GitHub
   Action name or ref. Detection is read-only. Each hostile item is stopped and
   moved to a sandbox copy; it is then stripped, quarantined or renamed to a
   marker in the copy only. The customer checkout never changes and is checked
   byte for byte before and after the room.
4. Run the checks in order on the defused copy: inventory (stack, build files,
   workflows, dependency manifests and secret-shaped strings), the existing
   workflow audit, `pip-audit` when a Python requirements file exists, then a
   build and test attempt for Python only. Any other stack is reported as out of
   scope.
5. Run child steps with no browser extensions and no user profile: a fresh
   empty home and empty browser profile, extension loading disabled, and the
   browser flags that block component extensions. A bundled extension in a
   scanned repo cannot act on the page it opens.
6. Run the fixed ten scenarios: missing config, corrupt config, empty secrets,
   network blocked, registry unreachable, a step that fails halfway, a cancelled
   job, a fork pull request, a schedule and a manual run. Each records ran or
   not-run, what happened, and one report class.
7. Stop a step at 5 minutes and the room at 20 minutes. A step that hits its
   limit becomes a `hangs past the limit` finding and the later checks continue.

The report classes are `root`, `connections`, `gaps`, `errors`,
`erroneous matters`, `malicious data`, `viruses` and `third-party`.

## Reports

Reports are written to `customers/<slug>/reports/` by default. The slug joins
the owner and repository name with a dash, for example
`KingVacua-apollyon-core`. Pass `--out-dir` to write somewhere else.

- `private.json` keeps everything: inventory, steps, scenarios, every finding,
  the full hostile chain, evidence, containment and neutralisation. It also
  carries the report watermark.
- `customer.md` shows at most the two heaviest items, each with where it starts,
  why it costs time and what to deal with first. A hostile item shows only that a
  problem was found at its level; it never shows the path, pattern, recipe or
  evidence. It never prints a full issue count.
- Both reports carry a small watermark: the customer slug, the run id, the UTC
  time, a short hash of the report body, and one line that says the report is
  issued to that customer only. The marker shows no method.
- `audit.jsonl` is the append-only private record of each run. Each line is one
  event with who asked, the repository, the commit, what the room did, findings
  counted by level only and the reports sent out. Time is Minneapolis time with
  the exact UTC time behind it. The lines are hash-chained so a rewritten line
  fails `verify_audit_trail`.

The licence is in `LICENCE` (proprietary, not open source). The trade secret
register is in `docs/trade-secrets.md`; its exact string list is in
`config/trade-secrets.json`.

## Run by hand

Use the `customer sandbox` workflow (`workflow_dispatch`) with the repository as
`owner/repo` and the pinned full commit SHA. The reports stay in the run as the
`sandbox-report` artifact, with `customer.md`, `private.json` and `audit.jsonl`.
For the command line, use `python3 scripts/customer_sandbox.py --help`.

Add an approved public repository to `config/customer-sandbox-allowlist.json`
before scanning it. Private repositories are refused until Jermont decides
whether private customers are accepted.

Hybrid-issue scenarios and the three scales are the next piece and are not in
this room yet.
