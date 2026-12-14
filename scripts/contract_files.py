#!/usr/bin/env python3
"""Write the contract files properly, and check the contract itself.

`render()` writes every bot-owned file need of one checkout into a folder, with
a manifest that names the source template and the sha256. It never writes into a
repo, and it never writes a protected path.

`check()` answers one question: is the contract consistent? It fails when a repo
needs a file under its own protected paths, when a template is missing, or when
a repo in `uptime/repos.txt` is not in the contract.

The command line is in `contract.py`.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os

from contract_model import (
    DEFAULT_CONTRACT,
    DIFFERS,
    MISSING,
    PRESENT,
    REPOS_TXT,
    ROOT,
    SCHEMA,
    ContractError,
    find_repo,
    inside,
    is_protected,
    load,
    read_bytes,
    read_text,
    render_template,
    templates_dir,
)
from contract_plan import plan


def render(root, repo_name=None, out_dir=None, contract=None, folder=None, dry_run=False):
    """Write every bot-owned file need of one checkout into out_dir.

    A protected path is reported and never written. Returns (written, skipped).
    """
    contract = contract or load()
    folder = folder or templates_dir()
    result = plan(root, repo_name, contract, folder)
    if not result["registered"]:
        raise ContractError(
            "%s is not in contract/contract.json. Add it there first, so every tool knows "
            "what to write." % result["repo"]
        )
    written, skipped = [], []
    for need in result["needs"]:
        if need["state"] == PRESENT:
            continue
        if need["who"] != "bot" or need["state"] not in (MISSING, DIFFERS):
            skipped.append((need, need["state"]))
            continue
        target = os.path.join(out_dir, *result["repo"].split("/"))
        dest = os.path.join(target, *need["path"].split("/"))
        if not inside(out_dir, dest):
            skipped.append((need, "outside the output folder"))
            continue
        if not dry_run:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "w", encoding="utf-8") as handle:
                handle.write(render_template(need["template"], folder, result["repo"]))
        written.append((need, dest))
    if not dry_run and written:
        manifest = {
            "schema_version": SCHEMA,
            "repo": result["repo"],
            "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "files": [
                {
                    "path": need["path"],
                    "from": "contract/templates/%s" % need["template"],
                    "rule": need["rule"],
                    "sha256": hashlib.sha256(read_bytes(dest)).hexdigest(),
                    "copy_to": "%s/%s" % (result["repo"], need["path"]),
                }
                for need, dest in written
            ],
        }
        folder_out = os.path.join(out_dir, *result["repo"].split("/"))
        with open(os.path.join(folder_out, "manifest.json"), "w", encoding="utf-8") as handle:
            json.dump(manifest, handle, indent=2)
            handle.write("\n")
    return written, skipped


def registered_repos(contract, repos_txt=REPOS_TXT):
    """Repos the weekly audit checks that the contract does not know."""
    if not os.path.isfile(repos_txt):
        return []
    names = []
    for line in read_text(repos_txt).splitlines():
        name = line.strip()
        if not name or name.startswith("#"):
            continue
        names.append(name)
    return [name for name in names if find_repo(contract, name) is None]


def check(contract_path=None, repos_txt=REPOS_TXT):
    """Problems with the contract, as lines a person can act on."""
    path = contract_path or DEFAULT_CONTRACT
    try:
        contract = load(path)
    except ContractError as error:
        return ["%s" % error]
    problems = []
    folder = templates_dir(path)
    for name, spec in contract["repos"].items():
        protected = spec.get("protected") or []
        for key in spec.get("needs") or []:
            need = contract["needs"][key]
            if need.get("kind") == "file" and is_protected(need["path"], protected):
                problems.append(
                    "repo %s: need %s writes %s, which the same repo protects. A protected path "
                    "can never be written by a tool." % (name, key, need["path"])
                )
            if need.get("kind") == "file" and need.get("template"):
                try:
                    render_template(need["template"], folder, name)
                except OSError as error:
                    problems.append("repo %s: need %s: %s" % (name, key, error))
    if os.path.isfile(repos_txt):
        for name in registered_repos(contract, repos_txt):
            problems.append(
                "repo %s is in %s but not in the contract. Add it, so a tool knows its needs."
                % (name, os.path.relpath(repos_txt, ROOT))
            )
    return problems
