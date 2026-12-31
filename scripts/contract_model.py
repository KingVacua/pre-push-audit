#!/usr/bin/env python3
"""The repo contract: read the list, check it, and judge one need.

`contract/contract.json` names each repo and the needs that apply to it. This
module holds the schema and the small helpers. `contract_plan.py` turns the
list into a plan per checkout, `contract.py` is the command line and the file
writer.

A need is a `file` (a fixed path, written from `contract/templates/`), a `rule`
(proved by the checker) or a `setting` (only the owner can change it). A need
also says when it is due: `weekly`, `on-change` or `manual`.

A repo may set `protected` globs. A matching path is always reported and never
written, so the data path filters in my-device and vacua-inbox stay untouched.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import fnmatch
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_CONTRACT = os.path.join(ROOT, "contract", "contract.json")
DEFAULT_STATE = os.path.join(ROOT, "status", "contract-state.json")
REPOS_TXT = os.path.join(ROOT, "uptime", "repos.txt")
SCHEMA = 1
WHEN = ("weekly", "on-change", "manual")
WHO = ("bot", "owner")
KINDS = ("file", "rule", "setting")

# States a need can have in a checkout.
PRESENT = "present"
MISSING = "missing"
DIFFERS = "differs"
PROTECTED = "protected"
COVERED = "covered"
OWNER = "owner"
OPEN_STATES = (MISSING, DIFFERS, PROTECTED)


class ContractError(RuntimeError):
    """The contract file is wrong, so no tool can act on it."""


def read_text(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def read_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


def load(path=None):
    """Read the contract and check it. Raise ContractError when it is wrong."""
    path = path or DEFAULT_CONTRACT
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        raise ContractError("%s does not exist" % path)
    except ValueError as error:
        raise ContractError("%s is not JSON (%s)" % (path, error))
    problems = validate(data, os.path.dirname(path))
    if problems:
        raise ContractError("%s: %s" % (path, "; ".join(problems)))
    return data


def validate(data, contract_dir):
    """Return a list of problems; an empty list means the contract is usable."""
    problems = []
    if data.get("schema_version") != SCHEMA:
        problems.append("schema_version must be %d" % SCHEMA)
    needs = data.get("needs")
    repos = data.get("repos")
    if not isinstance(needs, dict) or not needs:
        return problems + ["`needs` must be a non-empty object"]
    if not isinstance(repos, dict) or not repos:
        return problems + ["`repos` must be a non-empty object"]

    for key, spec in needs.items():
        if not isinstance(spec, dict):
            problems.append("need %s must be an object" % key)
            continue
        kind = spec.get("kind")
        if kind not in KINDS:
            problems.append("need %s: kind must be one of %s" % (key, ", ".join(KINDS)))
        if spec.get("when") not in WHEN:
            problems.append("need %s: when must be one of %s" % (key, ", ".join(WHEN)))
        if spec.get("who") not in WHO:
            problems.append("need %s: who must be one of %s" % (key, ", ".join(WHO)))
        if kind == "file":
            path = spec.get("path")
            if not isinstance(path, str) or not path:
                problems.append("need %s: a file need must have a path" % key)
            elif path.startswith("/") or ".." in path.split("/"):
                problems.append("need %s: path must be relative and inside the repo" % key)
            template = spec.get("template")
            if template is not None:
                source = os.path.join(contract_dir, "templates", str(template))
                if not os.path.isfile(source):
                    problems.append("need %s: template %s is missing" % (key, template))
        if kind != "file" and spec.get("path"):
            problems.append("need %s: only a file need has a path" % key)
        if "compare" in spec and not isinstance(spec["compare"], bool):
            problems.append("need %s: compare must be true or false" % key)
        if spec.get("compare") and not spec.get("template"):
            problems.append("need %s: compare needs a template" % key)

    for name, spec in repos.items():
        if "/" not in name:
            problems.append("repo %s must be owner/name" % name)
        if not isinstance(spec, dict):
            problems.append("repo %s must be an object" % name)
            continue
        for key in spec.get("needs") or []:
            if key not in needs:
                problems.append("repo %s: need %s is not in `needs`" % (name, key))
        for pattern in spec.get("protected") or []:
            if not isinstance(pattern, str) or pattern.startswith("/") or ".." in pattern.split("/"):
                problems.append("repo %s: protected pattern %r must be relative" % (name, pattern))
    excluded = data.get("excluded")
    if excluded is not None:
        if not isinstance(excluded, dict):
            problems.append("`excluded` must be an object")
        else:
            for name, spec in excluded.items():
                if not isinstance(name, str) or len(name.split("/")) != 2 or not all(name.split("/")):
                    problems.append("excluded repo %s must be owner/name" % name)
                if name in repos:
                    problems.append("repo %s is in both `repos` and `excluded`" % name)
                if not isinstance(spec, dict):
                    problems.append("excluded repo %s must be an object" % name)
                    continue
                for field in ("reason", "follow_up"):
                    value = spec.get(field)
                    if not isinstance(value, str) or not value.strip():
                        problems.append("excluded repo %s: field %s must be a non-empty string" % (name, field))
    return problems


def find_repo(contract, repo_name):
    """The contract name for a repo, or None.

    The full name `owner/name` and the bare directory name both match, and a
    case difference is accepted, so a clone folder works without a flag.
    """
    if repo_name in contract["repos"]:
        return repo_name
    wanted = repo_name.lower()
    short = wanted.rsplit("/", 1)[-1]
    matches = [
        name
        for name in contract["repos"]
        if name.lower() == wanted or name.lower().rsplit("/", 1)[-1] == short
    ]
    return matches[0] if len(matches) == 1 else None


def templates_dir(contract_path=None):
    path = contract_path or DEFAULT_CONTRACT
    return os.path.join(os.path.dirname(path), "templates")


def inside(root, path):
    """True when path stays inside root."""
    root_abs = os.path.abspath(root)
    target = os.path.abspath(path)
    return target == root_abs or target.startswith(root_abs + os.sep)


def is_protected(rel, patterns):
    """True when a repo-relative path matches a protected glob."""
    return any(fnmatch.fnmatch(rel, pattern) for pattern in patterns or [])


def render_template(name, folder, repo_name):
    """The text of one template, with the repo name filled in."""
    owner, _slash, short = repo_name.partition("/")
    text = read_text(os.path.join(folder, name))
    return text.replace("{{repo}}", repo_name).replace("{{owner}}", owner).replace("{{name}}", short)


def write_action(spec, repo_name, state):
    """The sentence a person or a bot needs to act on one need."""
    path = spec.get("path")
    if state == PROTECTED:
        return (
            "%s is protected in %s. Do not touch it: the owner keeps this path. "
            "Report it and stop." % (path, repo_name)
        )
    if spec.get("kind") == "setting":
        return spec.get("why") or "Change it in the repository settings."
    if spec.get("kind") == "rule":
        return spec.get("why") or "The checker proves this rule."
    if state == DIFFERS:
        return (
            "%s is not the current template. Render templates/%s and copy it over, so every repo "
            "reads the same." % (path, spec.get("template"))
        )
    if spec.get("template"):
        return "Write %s from contract/templates/%s." % (path, spec.get("template"))
    return "Write %s, like the other repos have it." % path
