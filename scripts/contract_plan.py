#!/usr/bin/env python3
"""What one checkout still needs, and the state file every tool reads.

`plan()` answers one repo. `state()` answers many, and adds a few short notes,
one per reader, with a due date. The schema and the helpers come from
`contract_model.py`; the command line is in `contract.py`.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import datetime as dt
import os

from contract_model import (
    COVERED,
    DIFFERS,
    MISSING,
    OPEN_STATES,
    OWNER,
    PRESENT,
    PROTECTED,
    SCHEMA,
    find_repo,
    inside,
    is_protected,
    load,
    read_text,
    render_template,
    templates_dir,
    write_action,
)


def need_state(root, spec, folder, repo_name, protected):
    """The state of one need in one checkout."""
    kind = spec.get("kind")
    if kind == "setting":
        return OWNER
    if kind == "rule":
        return COVERED
    rel = spec["path"]
    if is_protected(rel, protected):
        return PROTECTED
    path = os.path.join(root, *rel.split("/"))
    if not inside(root, path):
        return MISSING
    if not os.path.isfile(path):
        return MISSING
    template = spec.get("template")
    if template and spec.get("compare") is True:
        want = render_template(template, folder, repo_name)
        try:
            have = read_text(path)
        except OSError:
            return MISSING
        if have != want:
            return DIFFERS
    return PRESENT


def plan(root, repo_name, contract=None, folder=None, include_all=False):
    """Every need of one checkout with its state, in contract order."""
    contract = contract or load()
    folder = folder or templates_dir()
    root = os.path.abspath(root)
    name = repo_name or os.path.basename(os.path.normpath(root))
    found = find_repo(contract, name)
    if found is None:
        return {
            "repo": name,
            "registered": False,
            "role": None,
            "needs": [
                {
                    "need": "registration",
                    "kind": "setting",
                    "path": None,
                    "template": None,
                    "rule": None,
                    "when": "manual",
                    "who": "owner",
                    "state": MISSING,
                    "action": "Add %s to contract/contract.json with the needs it must have. "
                    "Until then no tool knows what to write here." % name,
                }
            ],
            "open": 1,
        }
    spec = contract["repos"][found]
    protected = spec.get("protected") or []
    items = []
    for key in spec.get("needs") or []:
        need = contract["needs"][key]
        kind = need.get("kind")
        if kind != "file" and not include_all:
            continue
        state = need_state(root, need, folder, found, protected)
        items.append(
            {
                "need": key,
                "kind": kind,
                "path": need.get("path"),
                "template": need.get("template"),
                "rule": need.get("rule"),
                "when": need.get("when"),
                "who": need.get("who"),
                "state": state,
                "action": write_action(need, found, state) if state != PRESENT else "",
            }
        )
    return {
        "repo": found,
        "registered": True,
        "role": spec.get("role"),
        "note": spec.get("note", ""),
        "needs": items,
        "open": len([item for item in items if item["state"] in OPEN_STATES]),
        "ok": len([item for item in items if item["state"] == PRESENT]),
    }


def next_monday(now=None):
    """The date of the next Monday run, 09:11 UTC, as ISO text."""
    now = now or dt.datetime.now(dt.timezone.utc)
    days = (7 - now.weekday()) % 7
    if days == 0 and (now.hour, now.minute) >= (9, 11):
        days = 7
    day = (now + dt.timedelta(days=days)).date()
    return "%sT09:11Z" % day.isoformat()


def messages(plans, now=None):
    """Short notes per reader: what to write, where, and by when."""
    due = next_monday(now)
    groups = {}
    for plan_item in plans:
        for need in plan_item["needs"]:
            if need["state"] not in OPEN_STATES:
                continue
            groups.setdefault((need["who"], need["when"]), []).append((plan_item["repo"], need))
    out = []
    for (who, when), items in sorted(groups.items()):
        files = []
        for repo_name, need in items:
            files.append("%s/%s" % (repo_name, need["path"] or need["need"]))
        if when == "weekly":
            deadline = "by the Monday run at %s" % due
        elif when == "on-change":
            deadline = "when a workflow file changes"
        else:
            deadline = "when the owner decides"
        shown = ", ".join(files[:4]) + (", and %d more" % (len(files) - 4) if len(files) > 4 else "")
        if who == "bot":
            text = (
                "Write %d file(s) %s: %s. Use `python3 scripts/contract.py render <checkout> "
                "--out out/contract`." % (len(files), deadline, shown)
            )
        else:
            text = "%d item(s) need the owner %s: %s." % (len(files), deadline, shown)
        out.append({"to": who, "when": when, "due": due, "count": len(files), "text": text})
    return out


def state(plans, include_all=False, now=None):
    """The shared state file every tool may read."""
    if now is None:
        now = dt.datetime.now(dt.timezone.utc)
    open_items = []
    for plan_item in plans:
        for need in plan_item["needs"]:
            if need["state"] in OPEN_STATES:
                open_items.append(
                    {
                        "repo": plan_item["repo"],
                        "need": need["need"],
                        "path": need["path"],
                        "rule": need["rule"],
                        "when": need["when"],
                        "who": need["who"],
                        "state": need["state"],
                        "action": need["action"],
                    }
                )
    return {
        "schema_version": SCHEMA,
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "contract": "contract/contract.json",
        "repos_checked": len(plans),
        "repos_ready": len(
            [plan_item for plan_item in plans if plan_item["registered"] and plan_item["open"] == 0]
        ),
        "open": len(open_items),
        "needs": open_items,
        "messages": messages(plans, now),
    }
