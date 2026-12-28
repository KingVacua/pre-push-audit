#!/usr/bin/env python3
"""Generate docs/RUNBOOK.md from plans/knowledge/ci-causes.md.

Usage:
    python3 scripts/make_runbook.py [--root .] [--causes PATH] [--out PATH]

Each K entry becomes one short runbook entry with a symptom, two or three
first checks, a GitHub web-page fix when the entry names one, a repo fix, and
a wait-or-today line. Words come from the K entry. When the entry does not say
something, the line says `ask Buffy` instead of filling the gap.

Entries are ordered in three groups: fixes the owner can do in GitHub, fixes
that need a code change, then secrets or settings only the owner can create.
`scripts/runbook_check.py` guards the generated file against drift.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import os
import re
import sys

ASK = "ask Buffy"
DEFAULT_CAUSES = os.path.join("plans", "knowledge", "ci-causes.md")
DEFAULT_OUT = os.path.join("docs", "RUNBOOK.md")
HEADING = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2})\s+-\s+(?P<title>.+?)\s+\(K-(?P<num>\d+)\)\s+-\s+(?P<repos>.+?)\s*$"
)
SECTION = re.compile(
    r"^(Seen|Symptom|Cause|Evidence|Fixed by|Did not work|Prevention|Guard|"
    r"Fix|Rule|Decision|Final shape|Check first)(?: \(K-\d+\))?:\s*(.*)$"
)
PATH_TOKEN = re.compile(
    r"(?<![\w/.-])("
    r"(?:\.github|scripts|tests|hooks|plans|contract|uptime|docs|status|reports)/[A-Za-z0-9_./-]+"
    r"|[A-Za-z0-9_-][A-Za-z0-9_.-]*\.(?:py|yml|yaml|json|md|sh|txt)"
    r")"
)
ERROR_PATTERNS = (
    r"::error[^`\n]*?::",
    r"! \[rejected\][^`\n]*",
    r"error\[[A-Za-z0-9_-]+\]",
    r"unrecognized arguments: [^`\n]+",
    r"`has no [^`\n]+`",
    r"Process completed with exit code \d+",
)

GROUPS = (
    ("self", "Fix it yourself in GitHub"),
    ("code", "Fixes that need a code change"),
    ("owner", "Secrets or settings only you can create"),
)

CARRIER_SYNC_SECTION = (
    "## Carrier sync guard",
    "",
    "Before you merge a shared-file sync into a target repository, run:",
    "",
    "`python3 scripts/carrier_sync_guard.py --repo KingVacua/<repo> --branch <sync-branch>`",
    "",
    "Use `--dry-run` to read and print each step without cloning, running tests or "
    "writing anything. Add `--shared-file <path>` to require one exact changed shared "
    "file, `--allow-generated <path>` for another expected generated doc, `--timeout "
    "<seconds>` to change the default 600 second test cap, and `--main-sha <sha>` to "
    "check a specific new main SHA.",
    "",
    "The guard runs three steps in order and stops at the first failure:",
    "",
    "1. Branch scope. It proves the sync branch exists and that the diff from main "
    "changes only a shared file for that repository from `config/shared-files.json` "
    "plus its expected generated docs. Reject every other path.",
    "2. Target tests. It finds the target repository's own test command from its own "
    "files (`package.json` `scripts.test`, a `Makefile` `test:` target, or a pytest "
    "config such as `pytest.ini`, `pyproject.toml`, `setup.cfg` or `tox.ini`), clones "
    "the sync branch fresh, and runs that command with the time cap.",
    "3. Main runs. After merge, it reads the newest main workflow runs on the new main "
    "SHA and fails if any run is `failure`, `timed_out` or `startup_failure`, or if a "
    "run is not complete yet. When the branch is not merged yet, rerun the same command "
    "after merge (or pass `--main-sha <new-main-sha>`) to run this step.",
    "",
    "When step 2 finds no test command, the guard fails plainly with `no test command "
    "found` and you must not merge. Add a real test command to `package.json`, a "
    "`Makefile` `test` target or a pytest config in the target repository, or ask the "
    "owner to add one. Do not bypass the guard or add a fake command. A sync never "
    "merges with a red or skipped step: fix the branch, rerun the guard, and only then "
    "merge; after merge, check the newest main run and do not call it green until step "
    "3 passes.",
    "",
)

HEALER_SECTION = (
    "## Missed-run healer",
    "",
    "Every self-check repository carries `.github/workflows/heal-schedules.yml` and "
    "`.github/self-check/heal_missed_schedules.py` (canonical "
    "`scripts/heal_missed_schedules.py` in `KingVacua/pre-push-audit`). The healer "
    "runs every 30 minutes at :01 and :31 UTC and by hand with `workflow_dispatch` "
    "input `dry_run`, using only the repository's built-in `GITHUB_TOKEN`.",
    "",
    "Each run reads the local schedule map and recent `main` runs for every scheduled "
    "workflow. It dispatches a workflow only when its newest completed run is older "
    "than its expected cron gap and no dispatch happened in the last hour. It never "
    "dispatches itself or another repository. It skips a workflow that already has a "
    "queued or running run, a last run skipped or blocked by the runner quota or "
    "billing, and a new workflow with no run history on `main`. A dispatch error such "
    "as HTTP 403 or 422 prints one plain line and exits 0.",
    "",
    "The healer keeps one issue titled `Missed schedule healing` with marker "
    "`<!-- schedule-heal-summary -->` assigned to the owner. Read its table for the "
    "dispatched workflow, the last run age, expected gap and action. The body is "
    "updated in place and one comment is added only when the facts change; a repeat "
    "with no change does nothing, and no second issue is opened.",
    "",
)


def clean(text):
    """Collapse whitespace in one piece of an entry."""
    return re.sub(r"\s+", " ", text or "").strip()


def load_entries(path):
    """Read every K entry from a ci-causes.md file."""
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    headings = list(re.finditer(r"(?m)^##\s+(.*)$", text))
    entries = []
    for index, match in enumerate(headings):
        parsed = HEADING.match(match.group(1).strip())
        if not parsed:
            continue
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        body = text[match.end():end]
        sections = {}
        current = None
        buffer = []
        for raw in body.splitlines():
            section_match = SECTION.match(raw.rstrip())
            if section_match:
                if current is not None:
                    sections[current] = clean(" ".join(buffer))
                current = section_match.group(1).lower().replace(" ", "_")
                buffer = [section_match.group(2)]
            elif current is not None:
                buffer.append(raw)
        if current is not None:
            sections[current] = clean(" ".join(buffer))
        entries.append(
            {
                "id": "K-%s" % parsed.group("num"),
                "number": int(parsed.group("num")),
                "date": parsed.group("date"),
                "title": parsed.group("title").strip(),
                "repos": parsed.group("repos").strip(),
                "body": clean(body),
                "sections": sections,
            }
        )
    return sorted(entries, key=lambda entry: entry["number"])


def section(entry, name):
    """Return one labeled paragraph of an entry."""
    return entry["sections"].get(name, "")


def paths_in(text):
    """Return file or script paths in the order they appear in the text."""
    found = []
    for match in PATH_TOKEN.finditer(text or ""):
        value = match.group(1).rstrip(".,;:")
        if value and value not in found:
            found.append(value)
    return found


def python_commands(text):
    """Return `python3 ...` commands written in backticks."""
    commands = []
    for span in re.findall(r"`([^`]+)`", text or ""):
        command = span.strip().rstrip(".,;:")
        if command.startswith("python3 ") and command not in commands:
            commands.append(command)
    return commands


def error_snippet(entry):
    """Return one short error token from the entry, when it has one."""
    text = " ".join((section(entry, "cause"), section(entry, "evidence")))
    for pattern in ERROR_PATTERNS:
        match = re.search(pattern, text)
        if match:
            snippet = match.group(0).strip().strip("`")
            if snippet:
                return snippet[:90]
    return ""


def symptom(entry):
    """What the owner sees, taken from the heading and error token."""
    title = entry["title"].strip()
    snippet = error_snippet(entry)
    if snippet:
        return "%s (`%s`)." % (title, snippet)
    return "%s." % title


def evidence_step(entry):
    """First check: open the evidence run, command, or file named in the entry."""
    evidence = clean(section(entry, "evidence"))
    if not evidence:
        return ASK
    run = re.search(r"\brun\s+(\d{4,})\b", evidence)
    if run:
        details = []
        workflow = re.search(r"workflow\s+`([^`]+)`", evidence)
        if workflow:
            details.append("workflow `%s`" % workflow.group(1))
        step = re.search(r"step\s+`([^`]+)`", evidence)
        if step:
            details.append("step `%s`" % step.group(1))
        suffix = " (%s)" % ", ".join(details) if details else ""
        return "Open run %s%s." % (run.group(1), suffix)
    commands = python_commands(evidence)
    if commands:
        return "Run `%s`." % commands[0]
    if re.search(r"run history", evidence, re.IGNORECASE) and re.search(r"\bschedule\b", evidence, re.IGNORECASE):
        return "Open the Actions run history on `main` for event `schedule`."
    line_ref = re.search(r"((?:\.github|scripts|tests|hooks)/[A-Za-z0-9_./-]+):(\d+(?:-\d+)?)", evidence)
    if line_ref:
        where = "lines %s" % line_ref.group(2) if "-" in line_ref.group(2) else "line %s" % line_ref.group(2)
        return "Check `%s` at %s." % (line_ref.group(1), where)
    paths = paths_in(evidence)
    if paths:
        return "Check `%s`." % paths[0]
    return ASK


def check_steps(entry):
    """Two or three plain first checks, taken from the entry only."""
    explicit = clean(section(entry, "check_first"))
    if explicit:
        return [explicit]
    rule = clean(section(entry, "prevention") or section(entry, "rule"))
    fix = clean(section(entry, "fixed_by") or section(entry, "fix"))
    cause = clean(section(entry, "cause"))
    steps = []

    dispatch = re.search(r"(\bdispatch\b[^.;]*?\bby hand(?: first)?\b)", rule, re.IGNORECASE)
    if dispatch and re.search(r"look for the cause in", rule, re.IGNORECASE):
        steps.append("Check the P26 report for a stale schedule.")
        sentence = dispatch.group(1).strip()
        steps.append(sentence[0].upper() + sentence[1:] + ".")
        cause_part = re.search(r"look for the cause in ([^.;]+)", rule, re.IGNORECASE)
        if cause_part:
            steps.append("Look for the cause in %s." % cause_part.group(1).strip())
        return steps[:3]

    first = evidence_step(entry)
    if first != ASK:
        steps.append(first)

    joined_steps = " ".join(steps)
    commands = python_commands(rule) or python_commands(fix)
    command_paths = [paths_in(command)[0] for command in commands if paths_in(command)]
    if commands and not any(path in joined_steps for path in command_paths):
        shown = commands[:2]
        steps.append("Run %s." % " and ".join("`%s`" % command for command in shown))

    if len(steps) < 3:
        paths = paths_in(fix) or paths_in(rule) or paths_in(cause)
        fresh = [path for path in paths if path not in " ".join(steps)]
        if fresh:
            steps.append("Check %s." % ", ".join("`%s`" % path for path in fresh[:2]))

    while len(steps) < 2:
        steps.append(ASK)
    return steps[:3]


def web_fix(entry):
    """Return (text, kind) for a GitHub web-page fix, or ask Buffy."""
    for name in ("fixed_by", "fix", "decision", "prevention", "rule", "cause", "evidence"):
        text = clean(section(entry, name))
        for sentence in re.split(r"(?<=[.!?])\s+", text):
            if re.search(r"\b(Settings|web page|page|field)\b", sentence, re.IGNORECASE):
                return sentence.strip(), "page"
    for name in ("prevention", "rule", "fixed_by", "fix"):
        text = clean(section(entry, name))
        dispatch = re.search(r"(\bdispatch\b[^.;]*?\bby hand(?: first)?\b)", text, re.IGNORECASE)
        if dispatch:
            phrase = dispatch.group(1).strip()
            return (
                "%s for the exact page and field (the entry says: %s)" % (ASK, phrase),
                "hand",
            )
    return ASK, "ask"


def needs_owner_setting(entry):
    """True when the fix tells the owner to create a secret or setting."""
    text = " ".join(
        (
            clean(section(entry, "fixed_by") or section(entry, "fix")),
            clean(section(entry, "decision")),
        )
    )
    return bool(
        re.search(
            r"\b(add|create|make|set)\b[^.]*\b(secret|variable|ruleset|branch protection|"
            r"Dependabot alerts?|secret scanning)\b",
            text,
            re.IGNORECASE,
        )
    )


def repo_fix(entry):
    """The scripts or files to change, taken from the entry."""
    paths = []
    for name in ("fixed_by", "fix", "decision", "prevention", "rule", "cause"):
        for path in paths_in(section(entry, name)):
            if path not in paths:
                paths.append(path)
    if not paths:
        return ASK
    shown = ", ".join("`%s`" % path for path in paths[:4])
    extra = len(paths) - 4
    if extra > 0:
        shown += " and %d more in the entry" % extra
    return shown


def wait_label(entry):
    """Whether it can wait until morning or must be handled today."""
    text = entry["body"]
    if re.search(r"can wait until morning|wait until morning|tomorrow morning", text, re.IGNORECASE):
        return "can wait until morning"
    if re.search(r"must be handled today|handle (?:this )?today|fix today|by tonight", text, re.IGNORECASE):
        return "must be handled today"
    return ASK


def category(entry):
    """Place an entry in the self, code, or owner group."""
    text, kind = web_fix(entry)
    if needs_owner_setting(entry):
        return "owner"
    if kind in ("page", "hand") or (text != ASK and kind != "ask"):
        return "self"
    return "code"


def entry_lines(entry):
    """Return the label/value lines for one entry (five lines)."""
    steps = check_steps(entry)
    check_text = " ".join("%d) %s" % (index, step) for index, step in enumerate(steps, 1))
    web, _kind = web_fix(entry)
    return [
        ("What you see", symptom(entry)),
        ("Check first", check_text),
        ("Fix in GitHub web page", web),
        ("Fix in repo", repo_fix(entry)),
        ("Can it wait", wait_label(entry)),
    ]


def render(entries):
    """Return the full runbook markdown for the entries."""
    grouped = {key: [] for key, _title in GROUPS}
    for entry in entries:
        grouped[category(entry)].append(entry)
    ids = ", ".join(entry["id"] for entry in entries) if entries else "none"
    lines = [
        "# Runbook",
        "",
        "Generated from `plans/knowledge/ci-causes.md` by `scripts/make_runbook.py`. Do not edit this file by hand.",
        "",
        "This page lists every known failure, what you see, what to check first, and what to do. "
        "It covers %d entries: %s. Where an entry does not say something, the line says `%s`."
        % (len(entries), ids, ASK),
        "",
    ]
    lines.extend(HEALER_SECTION)
    lines.extend(CARRIER_SYNC_SECTION)
    for key, title in GROUPS:
        lines.append("## %s" % title)
        lines.append("")
        group = sorted(grouped[key], key=lambda entry: entry["number"])
        if not group:
            lines.append("None in the current knowledge base.")
            lines.append("")
            continue
        for entry in group:
            lines.append("### %s - %s" % (entry["id"], entry["title"]))
            for label, value in entry_lines(entry):
                lines.append("- %s: %s" % (label, value))
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Generate docs/RUNBOOK.md from ci-causes.md.")
    parser.add_argument("--root", default=".", help="repository root (default: .)")
    parser.add_argument("--causes", default=None, help="path to ci-causes.md")
    parser.add_argument("--out", default=None, help="path to write the runbook")
    args = parser.parse_args(argv)
    causes = args.causes or os.path.join(args.root, DEFAULT_CAUSES)
    out = args.out or os.path.join(args.root, DEFAULT_OUT)
    try:
        entries = load_entries(causes)
    except OSError as error:
        print("Cannot read %s: %s" % (causes, error), file=sys.stderr)
        return 1
    text = render(entries)
    folder = os.path.dirname(out)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(out, "w", encoding="utf-8") as handle:
        handle.write(text)
    print("Wrote %s with %d entries (%s)." % (out, len(entries), ", ".join(entry["id"] for entry in entries)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
