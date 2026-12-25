#!/usr/bin/env python3
"""Fixture helper that omits a missing launch value from the skip line."""
from __future__ import annotations

import os
import sys

WORKFLOW_SPECS = {
    "fixture run": {
        "file": "fixture.yml",
        "jobs": ("run",),
        "needs": ("FIXTURE_URL", "FIXTURE_TOKEN"),
    },
}


def needs_for(workflow):
    return tuple(WORKFLOW_SPECS[workflow]["needs"])


def _write_github_file(env, name, text):
    path = env.get(name, "")
    if not isinstance(path, str) or not path.strip():
        return
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(text)


def run(workflow, env=None, out=print):
    source = os.environ if env is None else env
    if workflow not in WORKFLOW_SPECS:
        out("FAIL launch gate: unknown workflow %s." % workflow)
        return 1
    missing = [
        name
        for name in needs_for(workflow)
        if not str(source.get(name, "")).strip()
    ]
    if missing:
        names = ", ".join(missing[:-1])
        out("SKIP %s: needs %s." % (workflow, names))
        _write_github_file(
            source,
            "GITHUB_STEP_SUMMARY",
            "Missing launch values: %s.\n" % names,
        )
        _write_github_file(
            source,
            "GITHUB_OUTPUT",
            "ready=false\nmissing=%s\n" % names,
        )
        return 0
    out("READY %s: all launch values are set." % workflow)
    _write_github_file(source, "GITHUB_OUTPUT", "ready=true\n")
    return 0


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("Error: usage: python3 scripts/launch_gate.py <workflow>")
        return 1
    return run(args[0])


if __name__ == "__main__":
    raise SystemExit(main())
