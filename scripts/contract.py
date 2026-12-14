#!/usr/bin/env python3
"""One contract for every repo: what it needs, when to write it, who writes it.

Commands (see contract/README.md for the full guide):

    contract.py plan    <checkout>     what one repo still needs
    contract.py state   <clones-dir>   one state file and short messages
    contract.py render  <checkout>     writes the exact files into a folder
    contract.py message                the messages of a state file only
    contract.py check                  the contract itself is consistent

The schema is in `contract_model.py`, the plan and the state in
`contract_plan.py`, the writer and the self-check in `contract_files.py`. This
file is the command line in front of them.

Exit codes: 0 nothing to write, 1 a need is open, 2 the contract cannot be read.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from contract_files import check, registered_repos, render  # noqa: F401  (re-exported)
from contract_model import (  # noqa: F401  (re-exported for tests and other tools)
    COVERED,
    DEFAULT_CONTRACT,
    DEFAULT_STATE,
    DIFFERS,
    MISSING,
    OPEN_STATES,
    OWNER,
    PRESENT,
    PROTECTED,
    REPOS_TXT,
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
    validate,
    write_action,
)
from contract_plan import (  # noqa: F401  (re-exported for tests and other tools)
    messages,
    need_state,
    next_monday,
    plan,
    state,
)


def print_plan(result):
    print("%s (%s)" % (result["repo"], result.get("role") or "not registered"))
    if result.get("note"):
        print("  note: %s" % result["note"])
    for need in result["needs"]:
        where = need["path"] or need["need"]
        rule = need["rule"] or "-"
        print(
            "  %-9s %-34s %-4s %-9s %-5s %s"
            % (need["state"], where, rule, need["when"], need["who"], need["action"])
        )
    print("%d open, %d present" % (result.get("open", 0), result.get("ok", 0)))
    return 1 if result.get("open") else 0


def print_messages(notes):
    for note in notes:
        print("%s (%s, %s): %s" % (note["to"], note["when"], note["due"], note["text"]))
    if not notes:
        print("Nothing to write. Every repo has what the contract asks for.")
    return 1 if notes else 0


def cmd_plan(args):
    result = plan(
        args.checkout, args.repo_name, contract=load(args.contract), folder=args.templates,
        include_all=args.all,
    )
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        return print_plan(result)
    return 1 if result["open"] else 0


def cmd_state(args):
    contract = load(args.contract)
    folder = templates_dir(args.contract)
    plans = []
    for entry in sorted(os.listdir(args.clones)):
        root = os.path.join(args.clones, entry)
        if not os.path.isdir(root) or not os.path.isdir(os.path.join(root, ".git")):
            continue
        plans.append(plan(root, entry, contract, folder, include_all=args.all))
    data = state(plans, args.all)
    out = args.out or DEFAULT_STATE
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)
        handle.write("\n")
    print(
        "%d repos checked, %d ready, %d open. State written to %s."
        % (data["repos_checked"], data["repos_ready"], data["open"], out)
    )
    print_messages(data["messages"])
    return 1 if data["open"] else 0


def cmd_render(args):
    written, skipped = render(
        args.checkout, args.repo_name, args.out, contract=load(args.contract), folder=args.templates,
        dry_run=args.dry_run,
    )
    for need, dest in written:
        print("wrote %s -> %s" % (need["path"], dest))
    for need, why in skipped:
        print("left alone %s (%s, %s)" % (need["path"] or need["need"], why, need["who"]))
    if not written and not skipped:
        print("Nothing to write. The checkout has every file the contract asks for.")
    return 0


def cmd_message(args):
    if os.path.isfile(args.state):
        data = json.loads(read_text(args.state))
        return print_messages(data.get("messages") or [])
    print("No state file at %s. Run `contract.py state <clones-dir>` first." % args.state)
    return 1


def cmd_check(args):
    problems = check(args.contract, args.repos)
    for problem in problems:
        print(problem)
    print("%d problems" % len(problems))
    return 1 if problems else 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="One contract for every repo: what it needs, when to write it, who writes it."
    )
    parser.add_argument("--contract", default=DEFAULT_CONTRACT, help="path to contract.json")
    parser.add_argument("--templates", default=None, help="templates folder (default: next to the contract)")
    sub = parser.add_subparsers(dest="command", required=True)

    plan_parser = sub.add_parser("plan", help="what one checkout still needs")
    plan_parser.add_argument("checkout")
    plan_parser.add_argument("--repo-name", default="")
    plan_parser.add_argument("--all", action="store_true", help="also list rule and setting needs")
    plan_parser.add_argument("--json", action="store_true")
    plan_parser.set_defaults(func=cmd_plan)

    state_parser = sub.add_parser("state", help="one state file and short messages for many checkouts")
    state_parser.add_argument("clones", help="folder of checkouts")
    state_parser.add_argument("--out", default="")
    state_parser.add_argument("--all", action="store_true")
    state_parser.set_defaults(func=cmd_state)

    render_parser = sub.add_parser("render", help="write the bot-owned files into a folder")
    render_parser.add_argument("checkout")
    render_parser.add_argument("--out", required=True)
    render_parser.add_argument("--repo-name", default="")
    render_parser.add_argument("--dry-run", action="store_true")
    render_parser.set_defaults(func=cmd_render)

    message_parser = sub.add_parser("message", help="print the messages of a state file")
    message_parser.add_argument("--state", default=DEFAULT_STATE)
    message_parser.set_defaults(func=cmd_message)

    check_parser = sub.add_parser("check", help="the contract is consistent")
    check_parser.add_argument("--repos", default=REPOS_TXT, help="the repo list to compare against")
    check_parser.set_defaults(func=cmd_check)

    args = parser.parse_args(argv)
    if args.templates is None:
        args.templates = templates_dir(args.contract)
    try:
        return args.func(args)
    except ContractError as error:
        print("contract error: %s" % error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
