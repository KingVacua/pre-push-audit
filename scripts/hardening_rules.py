#!/usr/bin/env python3
"""Rules P11 to P19: the workflow hardening findings of the audit of 2026-12-14.

Every rule here has a test in `tests/test_hardening_rules.py`. `scripts/check_all.py`
runs these rules together with P1 to P9 in `scripts/check_workflows.py`.

    P11 Every workflow has a `permissions:` block, at the top or on every job.
    P12 Every job has `timeout-minutes`, unless it calls a reusable workflow.
    P13 Every workflow has `concurrency:`, and a job that writes never cancels a
        run in progress (a reusable workflow takes the caller's group).
    P14 A checkout in a job that never pushes sets `persist-credentials: false`.
    P15 No secret on a command line: a secret comes from `env:` only, and no
        step echoes one.
    P16 A step that guards on a secret names that secret in its failure text.
    P17 No two scheduled workflows in one repo start on the same minute.
    P18 A repo with a `schedule:` workflow has a keepalive.
    P19 Every `uses:` pinned to a SHA carries the release in a comment.
    P33 The VacuaInterval K-19 registry baseline guard still exists.
    P34 No minute or hour cron field uses a range with a step (K-15).

Plain Python 3, no third-party packages. The YAML reader and the small helpers
come from `check_workflows.py`, which sits next to this file.
"""

from __future__ import annotations

import datetime as dt
import os
import re

from check_workflows import _flag_true, line_in_block, load_yaml, run_text, steps_of, workflow_files


# --------------------------------------------------------------------------- #
# Hardening rules P11 to P19 (from the audit of 2026-12-14)
# --------------------------------------------------------------------------- #

WRITE_MARKERS = (
    'git push',
    'gh pr create',
    'gh pr merge',
    'gh pr comment',
    'gh issue create',
    'gh issue comment',
    'gh issue close',
    'gh release create',
    'git commit',
)


def job_items(doc):
    """(name, job) for every job that is a mapping."""
    jobs = doc.data.get('jobs')
    if not isinstance(jobs, dict):
        return []
    return [(name, job) for name, job in jobs.items() if isinstance(job, dict)]


def _writes_permission(node):
    if isinstance(node, str):
        return node.strip().lower() == 'write-all'
    if not isinstance(node, dict):
        return False
    return any(isinstance(v, str) and v.strip().lower() == 'write' for v in node.values())


def _job_writes(job):
    """True when the job can write to the repo or to data."""
    if _writes_permission(job.get('permissions')):
        return True
    for step in job.get('steps') or []:
        if not isinstance(step, dict):
            continue
        text = run_text(step)
        if any(marker in text for marker in WRITE_MARKERS):
            return True
    return False


def secret_env(doc, job_name, step):
    """Map env name -> secret name for one step, job env first, then step env."""
    out = {}
    jobs = doc.data.get('jobs')
    job = jobs.get(job_name) if isinstance(jobs, dict) else None
    nodes = [job.get('env') if isinstance(job, dict) else None, step.get('env')]
    for node in nodes:
        if not isinstance(node, dict):
            continue
        for key, value in node.items():
            if not isinstance(value, str):
                continue
            for name in re.findall(r'secrets\.([A-Za-z0-9_]+)', value):
                out[str(key)] = name
    return out


def check_p11(doc):
    """Every workflow has a permissions block, at the top or on every job."""
    if 'permissions' in doc.data:
        return []
    jobs = job_items(doc)
    bare = [name for name, job in jobs if 'permissions' not in job]
    if not bare:
        return []
    return [
        (
            doc.line(('jobs',)),
            'P11',
            'no `permissions:` block, so job(s) %s get the repository default token scope. Add '
            '`permissions: {contents: read}` at the top, or on every job.' % ', '.join(bare),
        )
    ]


def check_p12(doc):
    """Every job has timeout-minutes, unless it calls a reusable workflow."""
    out = []
    for name, job in job_items(doc):
        line = doc.line(('jobs', name))
        if isinstance(job.get('uses'), str):
            if 'timeout-minutes' in job:
                out.append(
                    (
                        line,
                        'P12',
                        "job '%s' calls a reusable workflow with `uses:` and also sets "
                        '`timeout-minutes`, which GitHub rejects. Remove the timeout here and set it '
                        'in the called workflow.' % name,
                    )
                )
            continue
        if 'timeout-minutes' not in job:
            out.append(
                (
                    line,
                    'P12',
                    "job '%s' has no `timeout-minutes`, so a hung step can hold a runner for hours. "
                    'Add `timeout-minutes: 10`.' % name,
                )
            )
    return out


def _called_only(doc):
    """True when the workflow runs only when another workflow calls it."""
    triggers = doc.data.get('on')
    events = set()
    if isinstance(triggers, str):
        events = {triggers}
    elif isinstance(triggers, list):
        events = {e for e in triggers if isinstance(e, str)}
    elif isinstance(triggers, dict):
        events = set(triggers)
    return events == {'workflow_call'}


def check_p13(doc):
    """Every workflow has concurrency; a job that writes never cancels in progress."""
    out = []
    jobs = job_items(doc)
    node = doc.data.get('concurrency')
    if node is None and _called_only(doc):
        # A reusable workflow runs inside the caller's concurrency group.
        return out
    if node is None:
        out.append(
            (
                doc.line(('on',), 1),
                'P13',
                'no `concurrency:` block, so two pushes can run this workflow at the same time. Add '
                '`concurrency: {group: ${{ github.workflow }}-${{ github.ref }}, cancel-in-progress: false}`.',
            )
        )
    elif isinstance(node, dict) and _flag_true(node.get('cancel-in-progress')):
        if any(_job_writes(job) for _name, job in jobs):
            out.append(
                (
                    doc.line(('concurrency',)),
                    'P13',
                    '`cancel-in-progress: true` applies to a workflow whose job writes. A cancelled '
                    'write can leave a half-done commit. Use `false`.',
                )
            )
    for name, job in jobs:
        own = job.get('concurrency')
        if isinstance(own, dict) and _flag_true(own.get('cancel-in-progress')) and _job_writes(job):
            out.append(
                (
                    doc.line(('jobs', name, 'concurrency')),
                    'P13',
                    "job '%s' writes and its `concurrency` cancels a run in progress. Use "
                    '`cancel-in-progress: false`.' % name,
                )
            )
    return out


def check_p14(doc):
    """A checkout in a job that never pushes drops the stored credential."""
    out = []
    for name, job in job_items(doc):
        steps = job.get('steps') or []
        pushes = any(isinstance(step, dict) and 'git push' in run_text(step) for step in steps)
        if pushes:
            continue
        for index, step in enumerate(steps):
            if not isinstance(step, dict):
                continue
            uses = step.get('uses')
            if not isinstance(uses, str) or 'checkout' not in uses:
                continue
            with_node = step.get('with')
            value = with_node.get('persist-credentials') if isinstance(with_node, dict) else None
            if value is not None and not _flag_true(value):
                continue
            out.append(
                (
                    doc.line(('jobs', name, 'steps', index)),
                    'P14',
                    "job '%s' never pushes, so its checkout leaves the token in .git/config for "
                    'later steps. Add `with: persist-credentials: false`.' % name,
                )
            )
    return out


SECRET_EXPR = re.compile(r'\$\{\{\s*secrets\.([A-Za-z0-9_]+)\s*\}\}')
OPTION_WITH_SECRET = re.compile(
    r'(?:--?[Hup]|--header|--password|--token|extraheader)[ =:]+"?[^"\n]*\$\{?(?P<name>[A-Za-z_][A-Za-z0-9_]*)'
)


def check_p15(doc):
    """No secret on a command line, and no step echoes one."""
    out = []
    for job_name, _index, step, spath in steps_of(doc):
        text = run_text(step)
        if not text:
            continue
        env = secret_env(doc, job_name, step)
        for match in SECRET_EXPR.finditer(text):
            out.append(
                (
                    line_in_block(doc, spath, match.group(0)),
                    'P15',
                    'the script puts secrets.%s straight into the command text. Pass it in `env:` '
                    'and use $NAME, so the value is not on a command line.' % match.group(1),
                )
            )
        for raw in text.split('\n'):
            for printer in re.finditer(r'\b(?:echo|printf)\b', raw):
                tail = raw[printer.end():]
                for key, secret in env.items():
                    if not re.search(r'\$\{?%s\b' % re.escape(key), tail):
                        continue
                    out.append(
                        (
                            line_in_block(doc, spath, raw.strip()),
                            'P15',
                            'this line prints $%s, which holds secrets.%s. Do not echo a secret.'
                            % (key, secret),
                        )
                    )
                    break
        for match in OPTION_WITH_SECRET.finditer(text):
            key = match.group('name')
            if key not in env:
                continue
            out.append(
                (
                    line_in_block(doc, spath, match.group(0).strip()),
                    'P15',
                    'secrets.%s reaches a command line as $%s, where any process on the runner can '
                    'read it. Keep it in the environment: write a curl `--config` on stdin, or use a '
                    'git credential helper.' % (env[key], key),
                )
            )
    return out


def check_p16(doc):
    """A step that guards on a secret names that secret in its failure text."""
    out = []
    for job_name, _index, step, spath in steps_of(doc):
        text = run_text(step)
        if not text:
            continue
        env = secret_env(doc, job_name, step)
        if not env:
            continue
        for key, secret in env.items():
            pattern = r'(?:-z\s+"?\$\{?%s\b|!\s*-n\s+"?\$\{?%s\b)' % (
                re.escape(key),
                re.escape(key),
            )
            match = re.search(pattern, text)
            if not match:
                continue
            window = text[match.end():match.end() + 500]
            if secret in window:
                continue
            out.append(
                (
                    line_in_block(doc, spath, match.group(0)),
                    'P16',
                    'the guard on $%s (secrets.%s) fails with a message that does not name the '
                    "secret. Say '%s is not set'." % (key, secret, secret),
                )
            )
            break
    return out


def _expand_field(field, low, high):
    out = set()
    for part in field.split(','):
        step = 1
        if '/' in part:
            part, step_text = part.split('/', 1)
            step = int(step_text)
        if part == '*':
            first, last = low, high
        elif '-' in part:
            first, last = (int(value) for value in part.split('-', 1))
        else:
            first = last = int(part)
        out.update(range(first, last + 1, step))
    return out


def crons_of(doc):
    """Every cron string under `on.schedule`."""
    triggers = doc.data.get('on')
    node = triggers.get('schedule') if isinstance(triggers, dict) else None
    if not isinstance(node, list):
        return []
    return [str(item['cron']).strip() for item in node if isinstance(item, dict) and 'cron' in item]


def cron_times(cron, start, days=8):
    """Firing times of a 5-field cron as (day offset, hour, minute)."""
    fields = cron.split()
    if len(fields) != 5:
        return set()
    try:
        minutes = _expand_field(fields[0], 0, 59)
        hours = _expand_field(fields[1], 0, 23)
        days_of_month = _expand_field(fields[2], 1, 31)
        months = _expand_field(fields[3], 1, 12)
        days_of_week = {value % 7 for value in _expand_field(fields[4], 0, 6)}
    except ValueError:
        return set()
    out = set()
    for offset in range(days + 1):
        day = start + dt.timedelta(days=offset)
        if day.month not in months:
            continue
        day_ok = fields[2] == '*' or day.day in days_of_month
        week_ok = fields[4] == '*' or day.isoweekday() % 7 in days_of_week
        if fields[2] == '*' and fields[4] != '*':
            day_ok = week_ok
        elif fields[2] != '*' and fields[4] != '*':
            day_ok = day_ok or week_ok
        if not day_ok:
            continue
        for hour in hours:
            for minute in minutes:
                out.add((offset, hour, minute))
    return out


def _cron_line(doc, cron):
    triggers = doc.data.get('on')
    node = triggers.get('schedule') if isinstance(triggers, dict) else None
    if isinstance(node, list):
        for index, item in enumerate(node):
            if isinstance(item, dict) and str(item.get('cron', '')).strip() == cron:
                return doc.line(('on', 'schedule', index, 'cron'), doc.line(('on', 'schedule')))
    return doc.line(('on',))


def cron_entries(doc):
    """Every (cron, line) pair under `on.schedule`."""
    triggers = doc.data.get('on')
    node = triggers.get('schedule') if isinstance(triggers, dict) else None
    if not isinstance(node, list):
        return []
    out = []
    for index, item in enumerate(node):
        if not isinstance(item, dict) or 'cron' not in item:
            continue
        cron = str(item.get('cron', '')).strip().strip("'\"")
        if not cron:
            continue
        line = doc.line(
            ('on', 'schedule', index, 'cron'),
            doc.line(('on', 'schedule'), doc.line(('on',), 1)),
        )
        out.append((cron, int(line)))
    return out


def cron_range_step_fields(cron):
    """Return (field name, bad part) for each minute or hour range-step."""
    fields = str(cron).split()
    if len(fields) != 5:
        return []
    bad = []
    for index, name in enumerate(('minute', 'hour')):
        for part in fields[index].split(','):
            if '-' in part and '/' in part:
                bad.append((name, part))
    return bad


def check_p33(root, repo_name):
    """The VacuaInterval K-19 registry baseline guard still exists (rule P33)."""
    if repo_name not in ('KingVacua/VacuaInterval', 'VacuaInterval'):
        return []
    target = 'KingVacua/VacuaInterval'
    workflow = '.github/workflows/book-vacua-registry-baseline.yml'
    test_file = 'projects/BOOK-VACUA/adaptive/review_watch/test_refresh_registry.py'
    test_name = 'test_stale_source_commit_fails_even_when_sources_match_head'
    findings = []
    workflow_path = os.path.join(root, workflow.replace('/', os.sep))
    if not os.path.isfile(workflow_path):
        findings.append(
            (
                '%s/%s' % (target, workflow),
                1,
                'P33',
                'K-19 cross-repo guard is missing: this workflow must run '
                '`refresh_registry.py --check` for the BOOK-VACUA registry baseline.',
            )
        )
    else:
        with open(workflow_path, encoding='utf-8') as handle:
            text = handle.read()
        if 'refresh_registry.py --check' not in text:
            findings.append(
                (
                    '%s/%s' % (target, workflow),
                    1,
                    'P33',
                    'K-19 cross-repo guard is missing: this workflow no longer calls '
                    '`refresh_registry.py --check`.',
                )
            )
    test_path = os.path.join(root, test_file.replace('/', os.sep))
    if not os.path.isfile(test_path):
        findings.append(
            (
                '%s/%s' % (target, test_file),
                1,
                'P33',
                'K-19 cross-repo guard is missing: `%s` must cover the stale '
                '`source_commit` case.' % test_file,
            )
        )
    else:
        with open(test_path, encoding='utf-8') as handle:
            text = handle.read()
        if test_name not in text:
            findings.append(
                (
                    '%s/%s' % (target, test_file),
                    1,
                    'P33',
                    'K-19 cross-repo guard is missing: `%s` no longer contains `%s`.'
                    % (test_file, test_name),
                )
            )
    return findings


def check_p34(docs):
    """No minute or hour cron field uses a range with a step (rule P34)."""
    out = []
    for _rel, label, doc in docs:
        for cron, line in cron_entries(doc):
            for name, part in cron_range_step_fields(cron):
                out.append(
                    (
                        label,
                        line,
                        'P34',
                        'the %s field `%s` in `%s` uses a range with a step. GitHub can run '
                        'an offset range-step once and then stop (K-15). List the values '
                        '(for example `9,24,39,54` or `3,9,15,21`) or use the wildcard step '
                        '(`*/6`).' % (name, part, cron),
                    )
                )
    return out


def check_p17(docs):
    """No two scheduled workflows in one repo start on the same minute."""
    out = []
    start = dt.date(2026, 1, 5)  # a Monday
    entries = []
    for rel, label, doc in docs:
        for cron in crons_of(doc):
            entries.append((label, rel, doc, cron, cron_times(cron, start)))
    seen = set()
    for i, first in enumerate(entries):
        for second in entries[i + 1:]:
            if not (first[4] & second[4]):
                continue
            key = tuple(sorted((first[1] + '|' + first[3], second[1] + '|' + second[3])))
            if key in seen:
                continue
            seen.add(key)
            out.append(
                (
                    second[0],
                    _cron_line(second[2], second[3]),
                    'P17',
                    '%s (`%s`) starts at the same minute as %s (`%s`). Move one to a free minute, '
                    'so the two do not start together.' % (second[1], second[3], first[1], first[3]),
                )
            )
    return out


KEEPALIVE_FILE = '.github/keepalive.md'


def check_p18(docs, root, texts=None):
    """A repo that depends on a schedule has a keepalive."""
    scheduled = [entry for entry in docs if crons_of(entry[2])]
    if not scheduled:
        return []
    if os.path.isfile(os.path.join(root, KEEPALIVE_FILE)):
        return []
    for _rel, _label, doc in scheduled:
        # A scheduled workflow that commits keeps the repository active by itself.
        for _name, job in job_items(doc):
            if any(isinstance(step, dict) and 'git push' in run_text(step) for step in job.get('steps') or []):
                return []
    texts = texts or {}
    for rel, _label, _doc in docs:
        if 'keepalive' in texts.get(rel, '').lower():
            return []
    for _rel, _label, doc in docs:
        for _name, job in job_items(doc):
            for step in job.get('steps') or []:
                if isinstance(step, dict) and 'keepalive' in run_text(step).lower():
                    return []
    rel, label, doc = scheduled[0]
    return [
        (
            label,
            _cron_line(doc, crons_of(doc)[0]),
            'P18',
            'this repo has a `schedule:` workflow and no keepalive. GitHub switches a schedule off '
            'after 60 days without a commit. Add a monthly job that appends to %s, or let the '
            'pre-push-audit heartbeat write it on the 1st of each month.' % KEEPALIVE_FILE,
        )
    ]


RELEASE_COMMENT = re.compile(r'#\s*v?\d+(?:\.\d+)*\b')
SHA_PIN = re.compile(r'@[0-9a-f]{40}$')


def check_p19(doc, raw):
    """Every uses: pinned to a SHA carries the release in a comment."""
    out = []
    for name, job in job_items(doc):
        uses = job.get('uses')
        if isinstance(uses, str):
            out.extend(_p19_one(uses, doc.line(('jobs', name, 'uses')), raw))
    for _job, _index, step, spath in steps_of(doc):
        uses = step.get('uses')
        if isinstance(uses, str):
            out.extend(_p19_one(uses, doc.line(spath + ('uses',)), raw))
    return out


def _p19_one(uses, line, raw):
    value = uses.strip()
    if not SHA_PIN.search(value):
        return []
    if RELEASE_COMMENT.search(raw.get(line, '')):
        return []
    name = value.rsplit('@', 1)[0]
    return [
        (
            line,
            'P19',
            'action %s is pinned to a SHA with no release comment. Add `# v<version>` after the '
            'SHA, so a reader knows which release runs.' % name,
        )
    ]


def check_repo(root, repo_name):
    """Every P11 to P19 finding in one repo checkout."""
    findings = []
    docs, texts = [], {}
    for path in workflow_files(root):
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        label = "%s/%s" % (repo_name, rel) if repo_name else rel
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        doc = load_yaml(text)
        texts[rel] = text
        raw = {number + 1: line for number, line in enumerate(text.split("\n"))}
        docs.append((rel, label, doc))
        for group in (
            check_p11(doc),
            check_p12(doc),
            check_p13(doc),
            check_p14(doc),
            check_p15(doc),
            check_p16(doc),
            check_p19(doc, raw),
        ):
            for line, rule, message in group:
                findings.append((label, int(line), rule, message))
    for label, line, rule, message in (
        check_p17(docs) + check_p18(docs, root, texts) + check_p34(docs) + check_p33(root, repo_name)
    ):
        findings.append((label, int(line), rule, message))
    unique, seen = [], set()
    for finding in findings:
        if finding in seen:
            continue
        seen.add(finding)
        unique.append(finding)
    unique.sort(key=lambda f: (f[0], f[1], f[2]))
    return unique
