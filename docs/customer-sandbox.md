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
3. Run the checks in order: inventory (stack, build files, workflows, dependency
   manifests and secret-shaped strings), the existing workflow audit,
   `pip-audit` when a Python requirements file exists, then a build and test
   attempt for Python only. Any other stack is reported as out of scope.
4. Run the fixed ten scenarios: missing config, corrupt config, empty secrets,
   network blocked, registry unreachable, a step that fails halfway, a cancelled
   job, a fork pull request, a schedule and a manual run. Each records ran or
   not-run, what happened, and one report class.
5. Stop a step at 5 minutes and the room at 20 minutes. A step that hits its
   limit becomes a `hangs past the limit` finding and the later checks continue.

The report classes are `root`, `connections`, `gaps`, `errors`,
`erroneous matters`, `malicious data`, `viruses` and `third-party`.

## Reports

Reports are written to `customers/<slug>/reports/` by default. The slug joins
the owner and repository name with a dash, for example
`KingVacua-apollyon-core`. Pass `--out-dir` to write somewhere else.

- `private.json` keeps everything: inventory, steps, scenarios and every finding.
- `customer.md` shows at most the two heaviest items, each with where it starts,
  why it costs time and what to deal with first. It never prints a full issue
  count.

## Run by hand

Use the `customer sandbox` workflow (`workflow_dispatch`) with the repository as
`owner/repo` and the pinned full commit SHA. The reports stay in the run as the
`sandbox-report` artifact. For the command line, use
`python3 scripts/customer_sandbox.py --help`.

Add an approved public repository to `config/customer-sandbox-allowlist.json`
before scanning it. Private repositories are refused until Jermont decides
whether private customers are accepted.

The temporary helper `.github/workflows/__apply_sandbox.yml` moved this branch
tree and ran the pre-merge proof runs because GitHub dispatch only sees
workflows on the default branch. It is now a no-op and is ready to delete after
merge.

Hybrid-issue scenarios and the three scales are the next piece and are not in
this room yet.
