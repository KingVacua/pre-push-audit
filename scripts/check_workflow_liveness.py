#!/usr/bin/env python3
"""P118 / K-197: catch workflow files that would silently never run or never work.

Read-only.  Reads every workflow file in ``.github/workflows/`` below the
repository root, plus only local files those workflows point at.  It never
talks to the network and never changes a file.

Failures (exit 1):

1. The workflow file does not parse as YAML.
2. No ``on:`` trigger, an unknown trigger key, a bad ``schedule`` entry, or a
   ``cron`` value that is not a five-field string.
3. A ``cron`` value that can never fire: bad field count/range or a month/day
   combination that does not exist in the calendar.  A tracked once-style
   schedule whose time is in the past also fails.
4. A local reusable workflow ``uses:`` path that is missing, or a local action
   directory with no ``action.yml``/``action.yaml``.
5. A local reusable workflow call that passes an undeclared input or leaves a
   required input unsupplied (read from the called file's
   ``on.workflow_call.inputs``).
6. A reference to an undefined job in ``needs:``, or a reference to an output
   from a step/job that does not define it.
7. A present but empty ``permissions:`` block (top-level or job-level) on a job
   that pushes, comments or dispatches.
8. A runner label that appears only once in the repository and looks like a
   typo of a real GitHub-hosted runner label.  This is a warning only and
   never causes a non-zero exit.

Once-style schedules can be tracked in either of these places (absence is
fine and skips the check):

* a workflow comment ``# Once: 2026-12-31`` (optional ISO time after the date);
* ``config/once-schedules.json`` with a list or ``{"once": [...]}`` of
  ``{"workflow": ".github/workflows/name.yml", "at": "2026-12-31"}`` records
  (``date`` and ``run_at`` are accepted as aliases for ``at``).

What it does not cover: semantic correctness of ``run:`` scripts, action
versions or remote action existence, full schema validation of every trigger
filter, whether an external reusable workflow declares inputs (no network),
dynamic output names written by scripts, branch protection, or secrets.
"""

from __future__ import annotations

import argparse
import calendar
import datetime
import json
import os
import re
import sys

import workflow_text as wt

RULE = "P118"
CAUSE = "K-197"

SUPPORTED_EVENTS = {
    "branch_protection_rule",
    "check_run",
    "check_suite",
    "create",
    "delete",
    "deployment",
    "deployment_protection_rule",
    "deployment_status",
    "discussion",
    "discussion_comment",
    "fork",
    "gollum",
    "issue_comment",
    "issues",
    "label",
    "member",
    "membership",
    "merge_group",
    "milestone",
    "org_block",
    "organization",
    "package",
    "page_build",
    "ping",
    "project",
    "project_card",
    "project_column",
    "public",
    "pull_request",
    "pull_request_review",
    "pull_request_review_comment",
    "pull_request_target",
    "push",
    "registry_package",
    "release",
    "repository",
    "repository_dispatch",
    "repository_import",
    "repository_vulnerability_alert",
    "schedule",
    "secret_scanning_alert",
    "security_advisory",
    "status",
    "team",
    "team_add",
    "watch",
    "workflow_call",
    "workflow_dispatch",
    "workflow_run",
}

MONTH_NAMES = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}
WEEKDAY_NAMES = {
    "sun": 0,
    "mon": 1,
    "tue": 2,
    "wed": 3,
    "thu": 4,
    "fri": 5,
    "sat": 6,
}

# Real GitHub-hosted runner labels.  Used only to spot close typos.
KNOWN_RUNNER_LABELS = {
    "ubuntu-latest",
    "ubuntu-24.04",
    "ubuntu-24.04-arm",
    "ubuntu-22.04",
    "ubuntu-22.04-arm",
    "ubuntu-20.04",
    "ubuntu-18.04",
    "windows-latest",
    "windows-2025",
    "windows-2022",
    "windows-2019",
    "windows-11-arm",
    "macos-latest",
    "macos-15",
    "macos-15-intel",
    "macos-15-large",
    "macos-15-xlarge",
    "macos-14",
    "macos-14-large",
    "macos-14-xlarge",
    "macos-13",
    "macos-13-large",
    "macos-13-xlarge",
    "macos-12",
    "self-hosted",
    "linux",
    "windows",
    "macos",
    "arm",
    "arm64",
    "x64",
    "x86",
}

STEP_OUTPUT_RE = re.compile(
    r"steps\.([A-Za-z0-9_-]+)\.outputs\.([A-Za-z0-9_.-]+)"
)
NEEDS_OUTPUT_RE = re.compile(
    r"needs\.([A-Za-z0-9_-]+)\.outputs\.([A-Za-z0-9_.-]+)"
)
ONCE_COMMENT_RE = re.compile(
    r"(?im)^\s*#\s*(?:once|run\s+once)\s*:\s*"
    r"([0-9]{4}-[0-9]{2}-[0-9]{2}(?:[T ][0-9:.+-]+Z?)?)\s*$"
)
ISO_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}(?:[T ][0-9:.+-]+Z?)?$")

WRITE_PATTERNS = (
    (
        "pushes",
        re.compile(r"\bgit\s+push\b"),
    ),
    (
        "comments",
        re.compile(
            r"\bgh\s+(?:pr|issue)\s+comment\b"
            r"|\bgh\s+api\b[^\n]*\bcomments\b"
            r"|\bcreateComment\b|\bcreate_comment\b"
        ),
    ),
    (
        "dispatches",
        re.compile(
            r"\bgh\s+workflow\s+run\b"
            r"|\bgh\s+run\s+rerun\b"
            r"|\bgh\s+api\b[^\n]*\bdispatches\b"
            r"|\bdispatch_workflow\b|\bdispatch_workflows\b"
        ),
    ),
)


class CronError(ValueError):
    """A cron expression that cannot fire as written."""


def _message(text):
    text = text.strip()
    if not text.endswith("."):
        text += "."
    return "%s (%s)." % (text, CAUSE)


def _label(rel, repo_name):
    rel = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, rel) if repo_name else rel


def _line(doc, path, default=1):
    if doc is None:
        return default
    try:
        line = doc.line(path)
    except Exception:
        line = None
    return int(line) if line else default


def _workflow_name(data, rel):
    name = data.get("name") if isinstance(data, dict) else None
    if isinstance(name, str) and name.strip():
        return name.strip()
    return os.path.basename(rel)


def _is_empty_block(value):
    if value is None:
        return True
    if isinstance(value, (dict, list)):
        return len(value) == 0
    if isinstance(value, str):
        return value.strip() in ("", "{}", "[]", "null", "~")
    return False


def _inside(root_real, path):
    try:
        return os.path.commonpath([root_real, os.path.realpath(path)]) == root_real
    except (OSError, ValueError):
        return False


def _parse_value(token, names):
    token = token.strip()
    if not token:
        raise CronError("empty field")
    if names and token.lower() in names:
        return names[token.lower()]
    if not token.isdigit():
        raise CronError("field %r is not a number or known name" % token)
    return int(token)


def _parse_cron_field(field, index, raw):
    bounds = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))
    low, high = bounds[index]
    names = MONTH_NAMES if index == 3 else WEEKDAY_NAMES if index == 4 else None
    values = set()
    if not field:
        raise CronError("field %d is empty" % (index + 1))
    for part in field.split(","):
        part = part.strip()
        if not part:
            raise CronError("field %d has an empty list item" % (index + 1))
        step = 1
        base = part
        if "/" in part:
            base, step_text = part.split("/", 1)
            if not step_text.isdigit() or int(step_text) < 1:
                raise CronError(
                    "field %d step %r must be a positive number"
                    % (index + 1, step_text)
                )
            step = int(step_text)
        base = base.strip()
        if base in ("*", "?"):
            start, end = low, high
        elif "-" in base:
            left, right = base.split("-", 1)
            start = _parse_value(left, names)
            end = _parse_value(right, names)
            if start < low or end > high or start > end:
                raise CronError(
                    "field %d range %r is outside %d-%d or reversed"
                    % (index + 1, base, low, high)
                )
        else:
            start = _parse_value(base, names)
            if start < low or start > high:
                raise CronError(
                    "field %d value %r is outside %d-%d"
                    % (index + 1, base, low, high)
                )
            end = high if "/" in part else start
        values.update(range(start, end + 1, step))
    if index == 4:
        values = {0 if value == 7 else value for value in values}
    if not values:
        raise CronError("field %d matches no values" % (index + 1))
    return values


def parse_cron(expression):
    if not isinstance(expression, str):
        raise CronError("cron must be a five-field string")
    fields = expression.split()
    if len(fields) != 5:
        raise CronError(
            "cron %r has %d field(s); GitHub needs a five-field string"
            % (expression.strip(), len(fields))
        )
    return {
        "minute": _parse_cron_field(fields[0], 0, expression),
        "hour": _parse_cron_field(fields[1], 1, expression),
        "day": _parse_cron_field(fields[2], 2, expression),
        "month": _parse_cron_field(fields[3], 3, expression),
        "weekday": _parse_cron_field(fields[4], 4, expression),
        "day_wild": fields[2].strip() in ("*", "?"),
        "weekday_wild": fields[4].strip() in ("*", "?"),
    }


def cron_date_possible(parsed):
    months = sorted(parsed["month"])
    dom = parsed["day"]
    dow = parsed["weekday"]
    for year in range(2000, 2400):
        for month in months:
            days = calendar.monthrange(year, month)[1]
            for day in range(1, days + 1):
                dom_match = day in dom
                weekday = (datetime.date(year, month, day).weekday() + 1) % 7
                dow_match = weekday in dow
                if parsed["day_wild"] and parsed["weekday_wild"]:
                    day_match = True
                elif parsed["day_wild"]:
                    day_match = dow_match
                elif parsed["weekday_wild"]:
                    day_match = dom_match
                else:
                    day_match = dom_match or dow_match
                if day_match:
                    return True
    return False


def _parse_iso(value):
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    if "T" in text or " " in text:
        parsed = datetime.datetime.fromisoformat(text.replace(" ", "T"))
    else:
        parsed = datetime.datetime.fromisoformat(text + "T00:00:00")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed.astimezone(datetime.timezone.utc)


def _parse_now(now):
    if now is None:
        return datetime.datetime.now(datetime.timezone.utc)
    if isinstance(now, datetime.datetime):
        return (
            now.replace(tzinfo=datetime.timezone.utc)
            if now.tzinfo is None
            else now.astimezone(datetime.timezone.utc)
        )
    if isinstance(now, datetime.date):
        return datetime.datetime(
            now.year, now.month, now.day, tzinfo=datetime.timezone.utc
        )
    return _parse_iso(str(now))


def _strings_in(value, path=()):
    """Yield (path tuple, string) for every string nested in a YAML value."""
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for key, child in value.items():
            yield from _strings_in(child, path + (key,))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _strings_in(child, path + (index,))


def _schedule_entries(entry):
    """Yield (line, index, item) for well-shaped schedule list entries."""
    data = entry["data"]
    doc = entry["doc"]
    on = data.get("on") if isinstance(data, dict) else None
    if not isinstance(on, dict) or "schedule" not in on:
        return
    schedule = on.get("schedule")
    if not isinstance(schedule, list):
        return
    for index, item in enumerate(schedule):
        line = _line(
            doc,
            ("on", "schedule", index, "cron"),
            _line(doc, ("on", "schedule", index), _line(doc, ("on", "schedule"))),
        )
        yield line, index, item


def _iter_valid_crons(entry):
    """Yield (line, cron) for schedule entries that are five-field strings."""
    for line, _, item in _schedule_entries(entry):
        if not isinstance(item, dict):
            continue
        if set(item.keys()) - {"cron"}:
            continue
        value = item.get("cron")
        if isinstance(value, str) and len(value.split()) == 5:
            yield line, value


def _check_trigger(entry, findings):
    data = entry["data"]
    doc = entry["doc"]
    rel = entry["rel"]
    wf = entry["wf"]
    if "on" not in data:
        findings.append(
            (
                _label(rel, entry["repo_name"]),
                _line(doc, ("jobs",), 1),
                RULE,
                _message(
                    "workflow %r has no `on:` trigger, so no job can ever run" % wf
                ),
            )
        )
        return
    on = data.get("on")
    on_line = _line(doc, ("on",), 1)
    if on is None or _is_empty_block(on):
        findings.append(
            (
                _label(rel, entry["repo_name"]),
                on_line,
                RULE,
                _message(
                    "workflow %r has an empty `on:` trigger, so no job can ever run"
                    % wf
                ),
            )
        )
        return
    if isinstance(on, str):
        if on not in SUPPORTED_EVENTS:
            findings.append(
                (
                    _label(rel, entry["repo_name"]),
                    on_line,
                    RULE,
                    _message(
                        "workflow %r uses trigger %r, which is not a GitHub Actions event; "
                        "GitHub ignores it" % (wf, on)
                    ),
                )
            )
        return
    if isinstance(on, list):
        if not on:
            findings.append(
                (
                    _label(rel, entry["repo_name"]),
                    on_line,
                    RULE,
                    _message("workflow %r has an empty `on:` trigger" % wf),
                )
            )
        for index, event in enumerate(on):
            if not isinstance(event, str) or event not in SUPPORTED_EVENTS:
                findings.append(
                    (
                        _label(rel, entry["repo_name"]),
                        _line(doc, ("on", index), on_line),
                        RULE,
                        _message(
                            "workflow %r lists trigger %r, which is not a GitHub Actions "
                            "event; GitHub ignores it" % (wf, event)
                        ),
                    )
                )
        return
    if not isinstance(on, dict):
        findings.append(
            (
                _label(rel, entry["repo_name"]),
                on_line,
                RULE,
                _message(
                    "workflow %r has an `on:` trigger that is not an event name, list or mapping"
                    % wf
                ),
            )
        )
        return
    if not on:
        findings.append(
            (
                _label(rel, entry["repo_name"]),
                on_line,
                RULE,
                _message("workflow %r has an empty `on:` trigger" % wf),
            )
        )
        return
    for event, config in on.items():
        event_line = _line(doc, ("on", event), on_line)
        if not isinstance(event, str) or event not in SUPPORTED_EVENTS:
            findings.append(
                (
                    _label(rel, entry["repo_name"]),
                    event_line,
                    RULE,
                    _message(
                        "workflow %r uses trigger key %r, which is not a GitHub Actions "
                        "event; GitHub ignores it" % (wf, event)
                    ),
                )
            )
            continue
        if event != "schedule":
            continue
        if not isinstance(config, list) or not config:
            findings.append(
                (
                    _label(rel, entry["repo_name"]),
                    event_line,
                    RULE,
                    _message(
                        "workflow %r has a `schedule:` trigger that is not a non-empty list "
                        "of cron entries" % wf
                    ),
                )
            )
            continue
        for line, index, item in _schedule_entries(entry):
            if not isinstance(item, dict):
                findings.append(
                    (
                        _label(rel, entry["repo_name"]),
                        line,
                        RULE,
                        _message(
                            "workflow %r schedule entry %d is not a mapping with a `cron` key"
                            % (wf, index + 1)
                        ),
                    )
                )
                continue
            unknown = sorted(str(key) for key in item if key != "cron")
            if unknown:
                findings.append(
                    (
                        _label(rel, entry["repo_name"]),
                        line,
                        RULE,
                        _message(
                            "workflow %r schedule entry %d has unknown key(s) %s that GitHub "
                            "ignores; only `cron` is allowed"
                            % (wf, index + 1, ", ".join(repr(key) for key in unknown))
                        ),
                    )
                )
            if "cron" not in item:
                findings.append(
                    (
                        _label(rel, entry["repo_name"]),
                        line,
                        RULE,
                        _message(
                            "workflow %r schedule entry %d has no `cron` key"
                            % (wf, index + 1)
                        ),
                    )
                )
                continue
            cron = item.get("cron")
            if not isinstance(cron, str):
                findings.append(
                    (
                        _label(rel, entry["repo_name"]),
                        line,
                        RULE,
                        _message(
                            "workflow %r schedule entry %d has a non-string `cron` value; "
                            "GitHub needs a five-field string" % (wf, index + 1)
                        ),
                    )
                )
                continue
            fields = cron.split()
            if len(fields) != 5:
                findings.append(
                    (
                        _label(rel, entry["repo_name"]),
                        line,
                        RULE,
                        _message(
                            "workflow %r schedule entry %d has cron %r with %d field(s); "
                            "GitHub needs a five-field string"
                            % (wf, index + 1, cron.strip(), len(fields))
                        ),
                    )
                )


def _check_schedules(entry, findings, now):
    rel = entry["rel"]
    wf = entry["wf"]
    for line, expression in _iter_valid_crons(entry):
        try:
            parsed = parse_cron(expression)
        except CronError as error:
            findings.append(
                (
                    _label(rel, entry["repo_name"]),
                    line,
                    RULE,
                    _message(
                        "workflow %r has cron %r that can never fire: %s"
                        % (wf, expression.strip(), error)
                    ),
                )
            )
            continue
        if not cron_date_possible(parsed):
            findings.append(
                (
                    _label(rel, entry["repo_name"]),
                    line,
                    RULE,
                    _message(
                        "workflow %r has cron %r that can never fire: no calendar date "
                        "matches its month, day-of-month and day-of-week fields"
                        % (wf, expression.strip())
                    ),
                )
            )


def _check_once_markers(entry, findings, now):
    rel = entry["rel"]
    wf = entry["wf"]
    text = entry["text"]
    for match in ONCE_COMMENT_RE.finditer(text):
        line = text.count("\n", 0, match.start()) + 1
        raw = match.group(1)
        try:
            when = _parse_iso(raw)
        except ValueError:
            findings.append(
                (
                    _label(rel, entry["repo_name"]),
                    line,
                    RULE,
                    _message(
                        "workflow %r has a `# Once:` marker with unreadable date %r"
                        % (wf, raw)
                    ),
                )
            )
            continue
        if when < now:
            findings.append(
                (
                    _label(rel, entry["repo_name"]),
                    line,
                    RULE,
                    _message(
                        "workflow %r is marked `Once: %s`, which is in the past; a one-time "
                        "schedule for it can never fire" % (wf, raw)
                    ),
                )
            )


def _load_yaml_file(root, rel_path):
    root_real = os.path.realpath(root)
    full = os.path.join(root, *rel_path.split("/"))
    if not _inside(root_real, full):
        return None, "path leaves the repository"
    if not os.path.isfile(full):
        return None, "file does not exist"
    try:
        text = wt.read_workflow_file(full)
    except wt.WorkflowReadError as error:
        return None, str(error).strip()
    try:
        doc = wt.load_yaml(text, strict=True)
    except Exception as error:
        return None, "does not parse as YAML (%s)" % _short_error(error)
    return doc, None


def _short_error(error):
    text = " ".join(str(error).split())
    return wt.short_text(text, 160) if hasattr(wt, "short_text") else text[:160]


def _local_rel_from_uses(value):
    path = value.strip().split("@", 1)[0]
    if not path.startswith("./"):
        return None
    rel = path[2:].strip()
    rel = rel.replace("\\", "/").lstrip("/")
    if not rel:
        return ""
    rel = os.path.normpath(rel).replace(os.sep, "/")
    return rel


def _is_workflow_file(rel):
    return rel.endswith((".yml", ".yaml"))


def _check_local_uses(entry, root, findings):
    data = entry["data"]
    doc = entry["doc"]
    rel = entry["rel"]
    wf = entry["wf"]
    jobs = data.get("jobs")
    if not isinstance(jobs, dict):
        return
    root_real = os.path.realpath(root)
    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            continue
        job_uses = job.get("uses")
        if isinstance(job_uses, str):
            local = _local_rel_from_uses(job_uses)
            if local is not None:
                line = _line(doc, ("jobs", job_name, "uses"))
                if not local or local.startswith("../") or os.path.isabs(local):
                    reason = "local reusable workflow path %r leaves the repository" % job_uses
                else:
                    full = os.path.join(root, *local.split("/"))
                    if not _inside(root_real, full):
                        reason = (
                            "local reusable workflow path %r resolves outside the repository"
                            % job_uses
                        )
                    elif not _is_workflow_file(local):
                        reason = (
                            "local reusable workflow path %r is not a .yml/.yaml file"
                            % job_uses
                        )
                    elif not os.path.isfile(full):
                        reason = (
                            "local reusable workflow path %r does not exist in the repository"
                            % job_uses
                        )
                    else:
                        reason = None
                if reason:
                    findings.append(
                        (
                            _label(rel, entry["repo_name"]),
                            line,
                            RULE,
                            _message(
                                "workflow %r job %r: %s" % (wf, job_name, reason)
                            ),
                        )
                    )
        steps = job.get("steps")
        if not isinstance(steps, list):
            continue
        for index, step in enumerate(steps):
            if not isinstance(step, dict) or not isinstance(step.get("uses"), str):
                continue
            uses = step.get("uses")
            local = _local_rel_from_uses(uses)
            if local is None:
                continue
            line = _line(doc, ("jobs", job_name, "steps", index, "uses"))
            reason = None
            if not local or local.startswith("../") or os.path.isabs(local):
                reason = "local path %r leaves the repository" % uses
            else:
                full = os.path.join(root, *local.split("/"))
                if not _inside(root_real, full):
                    reason = "local path %r resolves outside the repository" % uses
                elif _is_workflow_file(local):
                    if not os.path.isfile(full):
                        reason = (
                            "local reusable workflow path %r does not exist in the repository"
                            % uses
                        )
                elif not os.path.isdir(full):
                    reason = "local action directory %r does not exist" % uses
                elif not any(
                    os.path.isfile(os.path.join(full, marker))
                    for marker in ("action.yml", "action.yaml")
                ):
                    reason = "local action directory %r has no action.yml" % uses
            if reason:
                findings.append(
                    (
                        _label(rel, entry["repo_name"]),
                        line,
                        RULE,
                        _message(
                            "workflow %r job %r step %d: %s"
                            % (wf, job_name, index + 1, reason)
                        ),
                    )
                )


def _call_targets(entry):
    """Yield (line, context, job_name, uses, with_value) for local workflow calls."""
    data = entry["data"]
    doc = entry["doc"]
    jobs = data.get("jobs")
    if not isinstance(jobs, dict):
        return
    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            continue
        job_uses = job.get("uses")
        if isinstance(job_uses, str) and job_uses.strip().startswith("./"):
            local = _local_rel_from_uses(job_uses)
            if local is not None:
                yield (
                    _line(doc, ("jobs", job_name, "uses")),
                    "job",
                    job_name,
                    local,
                    job.get("with"),
                )
        steps = job.get("steps")
        if not isinstance(steps, list):
            continue
        for index, step in enumerate(steps):
            if not isinstance(step, dict):
                continue
            uses = step.get("uses")
            if isinstance(uses, str) and uses.strip().startswith("./"):
                local = _local_rel_from_uses(uses)
                if local is not None and _is_workflow_file(local):
                    yield (
                        _line(doc, ("jobs", job_name, "steps", index, "uses")),
                        "step",
                        "%s step %d" % (job_name, index + 1),
                        local,
                        step.get("with"),
                    )


def _check_reusable_inputs(entry, root, findings):
    wf = entry["wf"]
    rel = entry["rel"]
    for line, context, job_name, local, with_value in _call_targets(entry):
        if not local or local.startswith("../") or not _is_workflow_file(local):
            continue
        doc, problem = _load_yaml_file(root, local)
        if problem:
            # The missing-path finding is already produced by _check_local_uses.
            if "does not exist" in problem:
                continue
            findings.append(
                (
                    _label(rel, entry["repo_name"]),
                    line,
                    RULE,
                    _message(
                        "workflow %r job %r calls local reusable workflow %r, which %s"
                        % (wf, job_name, local, problem)
                    ),
                )
            )
            continue
        callee = doc.data if isinstance(doc.data, dict) else {}
        on = callee.get("on")
        if not isinstance(on, dict) or "workflow_call" not in on:
            findings.append(
                (
                    _label(rel, entry["repo_name"]),
                    line,
                    RULE,
                    _message(
                        "workflow %r job %r calls local reusable workflow %r, which has no "
                        "`on.workflow_call` trigger" % (wf, job_name, local)
                    ),
                )
            )
            continue
        call_cfg = on.get("workflow_call")
        inputs = (
            call_cfg.get("inputs")
            if isinstance(call_cfg, dict) and isinstance(call_cfg.get("inputs"), dict)
            else {}
        )
        if with_value is None:
            supplied = {}
        elif isinstance(with_value, dict):
            supplied = with_value
        else:
            findings.append(
                (
                    _label(rel, entry["repo_name"]),
                    line,
                    RULE,
                    _message(
                        "workflow %r job %r passes a `with:` value to %r that is not a mapping"
                        % (wf, job_name, local)
                    ),
                )
            )
            supplied = {}
        for name in supplied:
            if name not in inputs:
                findings.append(
                    (
                        _label(rel, entry["repo_name"]),
                        line,
                        RULE,
                        _message(
                            "workflow %r job %r passes input %r that local reusable workflow "
                            "%r does not declare under on.workflow_call.inputs"
                            % (wf, job_name, name, local)
                        ),
                    )
                )
        for name, spec in inputs.items():
            required = isinstance(spec, dict) and (
                spec.get("required") is True
                or (
                    isinstance(spec.get("required"), str)
                    and spec.get("required").strip().lower() == "true"
                )
            )
            if required and name not in supplied:
                findings.append(
                    (
                        _label(rel, entry["repo_name"]),
                        line,
                        RULE,
                        _message(
                            "workflow %r job %r leaves required input %r unsupplied for local "
                            "reusable workflow %r" % (wf, job_name, name, local)
                        ),
                    )
                )


def _detect_step_outputs_from_run(text):
    names = set()
    for match in re.finditer(
        r"::set-output\s+name=([A-Za-z_][A-Za-z0-9_-]*)", text
    ):
        names.add(match.group(1))
    for match in re.finditer(
        r"(?:>>|>)\s*\"?\$\{?GITHUB_OUTPUT\}?\"?", text
    ):
        before = text[max(0, match.start() - 240) : match.start()]
        for name in re.findall(
            r"(?:printf|echo)\s+[^\n]*?([A-Za-z_][A-Za-z0-9_-]*)=", before
        ):
            names.add(name)
    for line in text.splitlines():
        match = re.search(
            r"\b([A-Za-z_][A-Za-z0-9_-]*)=[^\n]*(?:>>|>)\s*\"?\$\{?GITHUB_OUTPUT\}?",
            line,
        )
        if match:
            names.add(match.group(1))
    return names or None


def _known_step_outputs(root, step):
    if not isinstance(step, dict):
        return None
    uses = step.get("uses")
    if isinstance(uses, str):
        local = _local_rel_from_uses(uses)
        if local is None or local.startswith("../") or os.path.isabs(local):
            return None
        full = os.path.join(root, *local.split("/"))
        if not os.path.isdir(full):
            return None
        for marker in ("action.yml", "action.yaml"):
            action_path = os.path.join(full, marker)
            if not os.path.isfile(action_path):
                continue
            doc, problem = _load_yaml_file(root, local + "/" + marker)
            if problem:
                return None
            data = doc.data if isinstance(doc.data, dict) else {}
            outputs = data.get("outputs")
            if isinstance(outputs, dict):
                return set(str(key) for key in outputs)
            return None
        return None
    run = step.get("run")
    if isinstance(run, str):
        writes_output = "GITHUB_OUTPUT" in run or "::set-output" in run
        calls_external = bool(
            re.search(
                r"\b(?:python3?|node|bash|sh|ruby|perl)\b|\S+\.(?:py|sh|js)\b",
                run,
            )
        )
        if calls_external:
            # A called script can write any output name, so do not guess.
            return None
        if not writes_output:
            return set()
        return _detect_step_outputs_from_run(run)
    return None


def _check_output_reference(
    entry,
    findings,
    job_name,
    ref_path,
    value,
    prior_ids,
    step_line_map,
    steps_by_id,
    all_jobs,
    root,
):
    rel = entry["rel"]
    wf = entry["wf"]
    doc = entry["doc"]
    line = _line(doc, ref_path, _line(doc, ("jobs", job_name)))
    for match in STEP_OUTPUT_RE.finditer(value):
        step_id, output_name = match.group(1), match.group(2)
        if step_id not in prior_ids:
            findings.append(
                (
                    _label(rel, entry["repo_name"]),
                    line,
                    RULE,
                    _message(
                        "workflow %r job %r references output steps.%s.outputs.%s, but the "
                        "job never defines a step with id %r before that reference"
                        % (wf, job_name, step_id, output_name, step_id)
                    ),
                )
            )
            continue
        step = steps_by_id.get(step_id)
        known = _known_step_outputs(root, step)
        if known is not None and output_name not in known:
            findings.append(
                (
                    _label(rel, entry["repo_name"]),
                    line,
                    RULE,
                    _message(
                        "workflow %r job %r references output steps.%s.outputs.%s, but step "
                        "%r never defines that output"
                        % (wf, job_name, step_id, output_name, step_id)
                    ),
                )
            )
    for match in NEEDS_OUTPUT_RE.finditer(value):
        needed, output_name = match.group(1), match.group(2)
        if needed not in all_jobs:
            findings.append(
                (
                    _label(rel, entry["repo_name"]),
                    line,
                    RULE,
                    _message(
                        "workflow %r job %r references output needs.%s.outputs.%s, but the "
                        "workflow has no job named %r"
                        % (wf, job_name, needed, output_name, needed)
                    ),
                )
            )
            continue
        target = all_jobs.get(needed)
        target_outputs = target.get("outputs") if isinstance(target, dict) else None
        declared = set(str(key) for key in target_outputs) if isinstance(target_outputs, dict) else set()
        if output_name not in declared:
            findings.append(
                (
                    _label(rel, entry["repo_name"]),
                    line,
                    RULE,
                    _message(
                        "workflow %r job %r references output needs.%s.outputs.%s, but job "
                        "%r never defines that output under `outputs:`"
                        % (wf, job_name, needed, output_name, needed)
                    ),
                )
            )


def _check_needs_and_outputs(entry, root, findings):
    data = entry["data"]
    doc = entry["doc"]
    rel = entry["rel"]
    wf = entry["wf"]
    jobs = data.get("jobs")
    if not isinstance(jobs, dict):
        return
    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            continue
        needs = job.get("needs")
        if isinstance(needs, str):
            needs_list = [needs]
        elif isinstance(needs, list):
            needs_list = needs
        else:
            needs_list = []
        needs_line = _line(doc, ("jobs", job_name, "needs"), _line(doc, ("jobs", job_name)))
        for needed in needs_list:
            if not isinstance(needed, str) or needed not in jobs:
                findings.append(
                    (
                        _label(rel, entry["repo_name"]),
                        needs_line,
                        RULE,
                        _message(
                            "workflow %r job %r has `needs: %s`, but no job has that name"
                            % (wf, job_name, needed)
                        ),
                    )
                )
        steps = job.get("steps")
        step_list = steps if isinstance(steps, list) else []
        all_ids = set()
        steps_by_id = {}
        step_index = {}
        for index, step in enumerate(step_list):
            if not isinstance(step, dict):
                continue
            step_id = step.get("id")
            if isinstance(step_id, str) and step_id.strip():
                step_id = step_id.strip()
                all_ids.add(step_id)
                steps_by_id.setdefault(step_id, step)
                step_index.setdefault(step_id, index)
        # Job-level outputs can refer to any step in the job.
        outputs = job.get("outputs")
        if isinstance(outputs, dict):
            for key, value in _strings_in(outputs, ("jobs", job_name, "outputs")):
                _check_output_reference(
                    entry,
                    findings,
                    job_name,
                    key,
                    value,
                    all_ids,
                    step_index,
                    steps_by_id,
                    jobs,
                    root,
                )
        # Job-level fields such as if/env can also name needs outputs.
        for key, value in _strings_in(
            {k: v for k, v in job.items() if k not in ("steps", "outputs")},
            ("jobs", job_name),
        ):
            _check_output_reference(
                entry,
                findings,
                job_name,
                key,
                value,
                all_ids,
                step_index,
                steps_by_id,
                jobs,
                root,
            )
        prior_ids = set()
        for index, step in enumerate(step_list):
            if not isinstance(step, dict):
                continue
            for path, value in _strings_in(step, ("jobs", job_name, "steps", index)):
                _check_output_reference(
                    entry,
                    findings,
                    job_name,
                    path,
                    value,
                    prior_ids,
                    step_index,
                    steps_by_id,
                    jobs,
                    root,
                )
            step_id = step.get("id")
            if isinstance(step_id, str) and step_id.strip():
                prior_ids.add(step_id.strip())


def _step_scan_text(step):
    chunks = []
    for key in ("run", "if", "name", "working-directory"):
        value = step.get(key)
        if isinstance(value, str):
            chunks.append(value)
    for key in ("env", "with"):
        value = step.get(key)
        for _, text in _strings_in(value):
            chunks.append(text)
    return "\n".join(chunks)


def _write_reason_for_job(job):
    steps = job.get("steps")
    if not isinstance(steps, list):
        return None
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            continue
        text = _step_scan_text(step)
        if not text:
            continue
        for reason, pattern in WRITE_PATTERNS:
            if pattern.search(text):
                return reason, index
    return None


def _check_empty_permissions(entry, findings):
    data = entry["data"]
    doc = entry["doc"]
    rel = entry["rel"]
    wf = entry["wf"]
    jobs = data.get("jobs")
    if not isinstance(jobs, dict):
        return
    top_present = "permissions" in data
    top_empty = top_present and _is_empty_block(data.get("permissions"))
    top_line = _line(doc, ("permissions",), _line(doc, ("jobs",)))
    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            continue
        found = _write_reason_for_job(job)
        if not found:
            continue
        reason, step_index = found
        job_present = "permissions" in job
        if job_present:
            effective_empty = _is_empty_block(job.get("permissions"))
            line = _line(
                doc,
                ("jobs", job_name, "permissions"),
                _line(doc, ("jobs", job_name, "steps", step_index)),
            )
            location = "job %r permissions" % job_name
        else:
            effective_empty = top_present and top_empty
            line = top_line if top_present else _line(doc, ("jobs", job_name))
            location = "top-level permissions"
        if not effective_empty:
            continue
        findings.append(
            (
                _label(rel, entry["repo_name"]),
                line,
                RULE,
                _message(
                    "workflow %r job %r %s but its %s block is present and empty, so the "
                    "token has no write scope"
                    % (wf, job_name, reason, location)
                ),
            )
        )


def _runs_on_labels(job):
    if not isinstance(job, dict) or "runs-on" not in job:
        return []
    value = job.get("runs-on")
    raw = []
    if isinstance(value, str):
        raw = [value]
    elif isinstance(value, list):
        raw = value
    elif isinstance(value, dict):
        labels = value.get("labels")
        if isinstance(labels, str):
            raw = [labels]
        elif isinstance(labels, list):
            raw = labels
    out = []
    for label in raw:
        if not isinstance(label, str):
            continue
        label = label.strip()
        if not label or "${{" in label:
            continue
        out.append(label)
    return out


def _levenshtein(left, right):
    if left == right:
        return 0
    if len(left) < len(right):
        left, right = right, left
    previous = list(range(len(right) + 1))
    for i, char_left in enumerate(left, 1):
        current = [i]
        for j, char_right in enumerate(right, 1):
            insert = current[j - 1] + 1
            delete = previous[j] + 1
            replace = previous[j - 1] + (char_left != char_right)
            current.append(min(insert, delete, replace))
        previous = current
    return previous[-1]


def _runner_warnings(entries, repo_name):
    occurrences = []
    counts = {}
    for entry in entries:
        data = entry["data"]
        doc = entry["doc"]
        jobs = data.get("jobs") if isinstance(data, dict) else None
        if not isinstance(jobs, dict):
            continue
        for job_name, job in jobs.items():
            if not isinstance(job, dict):
                continue
            line = _line(doc, ("jobs", job_name, "runs-on"), _line(doc, ("jobs", job_name)))
            for label in _runs_on_labels(job):
                key = label.casefold()
                counts[key] = counts.get(key, 0) + 1
                occurrences.append((entry, job_name, label, line))
    known = {label.casefold(): label for label in KNOWN_RUNNER_LABELS}
    warnings = []
    for entry, job_name, label, line in occurrences:
        key = label.casefold()
        if counts.get(key, 0) != 1:
            continue
        if key in known:
            continue
        nearest = None
        nearest_distance = None
        for known_key, original in known.items():
            distance = _levenshtein(key, known_key)
            if nearest_distance is None or distance < nearest_distance:
                nearest = original
                nearest_distance = distance
        if nearest is None or nearest_distance is None or nearest_distance > 2:
            continue
        if len(label) < 4:
            continue
        warnings.append(
            (
                _label(entry["rel"], repo_name),
                line,
                RULE,
                _message(
                    "workflow %r job %r uses runner label %r that no other workflow in the "
                    "repository uses; it looks like a typo of %r (warning only)"
                    % (entry["wf"], job_name, label, nearest)
                ),
            )
        )
    return warnings


def _check_once_tracker(root, entries, findings, now):
    root_real = os.path.realpath(root)
    tracker_rel = None
    for candidate in ("config/once-schedules.json", "data/once-schedules.json"):
        full = os.path.join(root, *candidate.split("/"))
        if os.path.isfile(full) and _inside(root_real, full):
            tracker_rel = candidate
            break
    if tracker_rel is None:
        return
    full = os.path.join(root, *tracker_rel.split("/"))
    try:
        with open(full, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError) as error:
        findings.append(
            (
                _label(tracker_rel, entries[0]["repo_name"] if entries else ""),
                1,
                RULE,
                _message("once-schedule tracker %r cannot be read as JSON: %s" % (tracker_rel, error)),
            )
        )
        return
    records = raw.get("once") if isinstance(raw, dict) else raw
    if not isinstance(records, list):
        findings.append(
            (
                _label(tracker_rel, entries[0]["repo_name"] if entries else ""),
                1,
                RULE,
                _message(
                    "once-schedule tracker %r must contain a list or an `once` list"
                    % tracker_rel
                ),
            )
        )
        return
    by_rel = {entry["rel"]: entry for entry in entries}
    for index, record in enumerate(records, 1):
        if not isinstance(record, dict):
            continue
        workflow = record.get("workflow") if isinstance(record.get("workflow"), str) else ""
        stamp = (
            record.get("at")
            if isinstance(record.get("at"), str)
            else record.get("date")
            if isinstance(record.get("date"), str)
            else record.get("run_at")
            if isinstance(record.get("run_at"), str)
            else ""
        )
        workflow = workflow.replace("\\", "/")
        if workflow.startswith("./"):
            workflow = workflow[2:]
        workflow = workflow.lstrip("/")
        if workflow and not workflow.startswith(".github/"):
            workflow = ".github/workflows/" + os.path.basename(workflow)
        entry = by_rel.get(workflow)
        repo_name = entries[0]["repo_name"] if entries else ""
        rel = entry["rel"] if entry else tracker_rel
        wf = entry["wf"] if entry else workflow or "once schedule"
        line = _line(entry["doc"], ("on", "schedule")) if entry else 1
        if not workflow or not stamp:
            findings.append(
                (
                    _label(rel, repo_name),
                    line,
                    RULE,
                    _message(
                        "once-schedule tracker %r record %d needs a `workflow` path and an "
                        "`at`/`date`/`run_at` timestamp" % (tracker_rel, index)
                    ),
                )
            )
            continue
        try:
            when = _parse_iso(stamp)
        except ValueError:
            findings.append(
                (
                    _label(rel, repo_name),
                    line,
                    RULE,
                    _message(
                        "once-schedule tracker %r record %d has unreadable date %r"
                        % (tracker_rel, index, stamp)
                    ),
                )
            )
            continue
        if when < now:
            findings.append(
                (
                    _label(rel, repo_name),
                    line,
                    RULE,
                    _message(
                        "workflow %r is tracked in %r with once time %s, which is in the past; "
                        "a one-time schedule for it can never fire"
                        % (wf, tracker_rel, stamp)
                    ),
                )
            )


def check_report(root, repo_name="", now=None):
    """Return {'findings': [...], 'warnings': [...], 'workflows': N}."""
    now_dt = _parse_now(now)
    paths, problems = wt.workflow_scan(root)
    findings = []
    warnings = []
    entries = []
    for rel, problem in problems:
        findings.append(
            (
                _label(rel, repo_name),
                1,
                RULE,
                _message(
                    "workflow file %r cannot be read: %s" % (rel, problem.strip().rstrip("."))
                ),
            )
        )
    for path in paths:
        rel = os.path.relpath(path, os.path.abspath(root)).replace(os.sep, "/")
        try:
            text = wt.read_workflow_file(path)
        except wt.WorkflowReadError as error:
            findings.append(
                (
                    _label(rel, repo_name),
                    1,
                    RULE,
                    _message(
                        "workflow file %r cannot be read: %s"
                        % (rel, str(error).strip().rstrip("."))
                    ),
                )
            )
            continue
        try:
            doc = wt.load_yaml(text, strict=True)
        except Exception as error:
            findings.append(
                (
                    _label(rel, repo_name),
                    1,
                    RULE,
                    _message(
                        "workflow %r does not parse as YAML: %s"
                        % (os.path.basename(rel), _short_error(error))
                    ),
                )
            )
            continue
        data = doc.data if isinstance(doc.data, dict) else {}
        entry = {
            "rel": rel,
            "path": path,
            "text": text,
            "doc": doc,
            "data": data,
            "wf": _workflow_name(data, rel),
            "repo_name": repo_name,
        }
        entries.append(entry)
    for entry in entries:
        data = entry["data"]
        jobs = data.get("jobs")
        if not isinstance(jobs, dict) or not jobs:
            findings.append(
                (
                    _label(entry["rel"], repo_name),
                    _line(entry["doc"], ("jobs",), 1),
                    RULE,
                    _message(
                        "workflow %r has no usable `jobs:` mapping, so no job can run"
                        % entry["wf"]
                    ),
                )
            )
            continue
        _check_trigger(entry, findings)
        _check_schedules(entry, findings, now_dt)
        _check_once_markers(entry, findings, now_dt)
        _check_local_uses(entry, root, findings)
        _check_reusable_inputs(entry, root, findings)
        _check_needs_and_outputs(entry, root, findings)
        _check_empty_permissions(entry, findings)
    _check_once_tracker(root, entries, findings, now_dt)
    warnings = _runner_warnings(entries, repo_name)
    return {
        "findings": findings,
        "warnings": warnings,
        "workflows": len(paths) + len(problems),
    }


def check_findings(root, repo_name="", now=None):
    """Findings only, in the tuple shape check_all expects."""
    return check_report(root, repo_name, now)["findings"]


def check_warnings(root, repo_name="", now=None):
    """Warning tuples only.  Warnings never fail the check."""
    return check_report(root, repo_name, now)["warnings"]


def _print_result(report):
    for label, line, rule, message in report["warnings"]:
        print("WARNING: %s:%s: %s %s" % (label, line, rule, message))
    for label, line, rule, message in report["findings"]:
        print("%s:%s: %s %s" % (label, line, rule, message))
    print("%d findings" % len(report["findings"]))


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="P118 / K-197 read-only workflow liveness checker"
    )
    parser.add_argument("root", nargs="?", default=".")
    parser.add_argument("--repo-name", default="")
    parser.add_argument("--check", action="store_true", help="run the check (the default)")
    parser.add_argument("--now", default=None, help="UTC reference time for once checks")
    args = parser.parse_args(argv)
    try:
        report = check_report(args.root, args.repo_name, args.now)
    except Exception as error:
        print("workflow liveness check crashed: %s" % _short_error(error))
        return 2
    _print_result(report)
    return 1 if report["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
