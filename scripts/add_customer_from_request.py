#!/usr/bin/env python3
"""Turn one stored service request into a customer folder.

Usage:
    python3 scripts/add_customer_from_request.py --request request.json
    python3 scripts/add_customer_from_request.py --repository owner/repo

The request is one JSON object with `name`, `email`, `repository` and `note`
fields, like one stored row from the vacua-site service request form. The
repository address may be a GitHub URL, an `owner/repo` value, a URL with a
trailing slash, or a URL ending in `.git`.

The script writes the same customer folder shape as the customer trial:
`customers/<owner>-<repo>/README.md` and `customers/<owner>-<repo>/state.txt`.
A new customer starts with the state `waiting for a first report`. Adding the
same repository again keeps one folder and keeps its current state. The
script also refreshes `customers/index.json`, a plain list for the private
owner page. It never sends mail and never takes payment.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import urllib.parse

import customer_scan

PRICE_LINE = "$19.77 per month"
STATE_FILE = "state.txt"
INDEX_FILE = "index.json"
WAITING = "waiting for a first report"
NEEDS_ACCESS = "needs access"
READY = "ready to send"
STATES = (WAITING, NEEDS_ACCESS, READY)
EXAMPLE_PREFIX = "EXAMPLE-"
REPOSITORY_LINE = re.compile(r"(?m)^-\s*Repository:\s*(.*?)\s*$")


class RequestError(RuntimeError):
    """The service request or address cannot be used."""


def clean_repository_address(value):
    """Return `owner/repo` from a GitHub address or an `owner/repo` value."""
    text = str(value or "").strip()
    if not text:
        raise RequestError("Refused: repository address is empty.")
    if "://" not in text and text.lower().startswith(("github.com/", "www.github.com/")):
        text = "https://" + text

    parsed = urllib.parse.urlsplit(text)
    if parsed.scheme or parsed.netloc:
        host = (parsed.hostname or parsed.netloc or "").lower()
        if host not in ("github.com", "www.github.com"):
            raise RequestError(
                "Refused: repository address must point to github.com."
            )
        path = parsed.path
    else:
        path = text
    path = path.strip().strip("/")
    parts = path.split("/")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise RequestError("Refused: repository must be written as owner/repo.")
    owner, name = parts
    if name.lower().endswith(".git"):
        name = name[:-4]
    try:
        owner, name = customer_scan.parse_repository("%s/%s" % (owner, name))
    except ValueError as error:
        raise RequestError(
            "Refused: repository must be written as owner/repo."
        ) from error
    return "%s/%s" % (owner, name)


def customer_folder(customers_dir, repository):
    """The customer folder path for one cleaned `owner/repo` value."""
    return os.path.join(customers_dir, customer_scan.report_slug(repository))


def state_path(folder):
    return os.path.join(folder, STATE_FILE)


def read_state(folder):
    """Return the stored state, or an empty string when it is absent."""
    try:
        with open(state_path(folder), encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        return ""


def write_state(folder, state):
    """Write one supported state to the customer's state file."""
    if state not in STATES:
        raise RequestError("Refused: unknown customer state: %s" % state)
    os.makedirs(folder, exist_ok=True)
    with open(state_path(folder), "w", encoding="utf-8") as handle:
        handle.write(state + "\n")


def repository_from_readme(folder):
    """Read and clean the repository address from a customer README."""
    path = os.path.join(folder, "README.md")
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError as error:
        raise RequestError("Refused: cannot read %s: %s" % (path, error)) from error
    match = REPOSITORY_LINE.search(text)
    if not match:
        raise RequestError("Refused: %s has no Repository line." % path)
    return clean_repository_address(match.group(1))


def readme_text(repository, date):
    """The README for a new customer folder, in the trial shape."""
    return (
        "# Customer: %s\n\n"
        "- Repository: https://github.com/%s\n"
        "- Start date: %s\n"
        "- Price: %s\n"
        "- Day 1 findings: not measured yet\n"
        "- Last monthly report: none\n\n"
        "## Fixed\n\n"
        % (repository, repository, date, PRICE_LINE)
    )


def load_request(path):
    """Read one stored service request JSON object from a file or stdin."""
    try:
        if path == "-":
            data = json.load(sys.stdin)
        else:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
    except (OSError, json.JSONDecodeError) as error:
        raise RequestError("Refused: cannot read service request: %s" % error) from error
    if not isinstance(data, dict):
        raise RequestError("Refused: the service request must be a JSON object.")
    repository = data.get("repository") or data.get("repo") or ""
    cleaned = clean_repository_address(repository)
    return {
        "name": str(data.get("name") or "").strip(),
        "email": str(data.get("email") or "").strip().lower(),
        "repository": cleaned,
        "note": str(data.get("note") or "").strip(),
    }


def _now_text(now=None):
    if now is None:
        moment = dt.datetime.now(dt.timezone.utc)
    elif isinstance(now, str):
        return now
    else:
        moment = now
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=dt.timezone.utc)
    return moment.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def refresh_index(customers_dir, changed_folder=None, now=None):
    """Rewrite customers/index.json with newest customers first."""
    index_path = os.path.join(customers_dir, INDEX_FILE)
    previous = {}
    try:
        with open(index_path, encoding="utf-8") as handle:
            old = json.load(handle)
        if not isinstance(old, dict):
            raise ValueError("customer index is not a JSON object")
        for item in old.get("customers") or []:
            if isinstance(item, dict) and item.get("folder"):
                previous[str(item["folder"])] = item
    except (OSError, ValueError, TypeError):
        previous = {}
    stamp = _now_text(now)
    entries = []
    if os.path.isdir(customers_dir):
        for name in sorted(os.listdir(customers_dir)):
            folder = os.path.join(customers_dir, name)
            if not os.path.isdir(folder) or name.startswith("."):
                continue
            if name.upper().startswith(EXAMPLE_PREFIX):
                continue
            try:
                repository = repository_from_readme(folder)
            except RequestError:
                repository = ""
            state = read_state(folder) or WAITING
            old = previous.get(name) or {}
            if (
                old.get("repository") == repository
                and old.get("state") == state
                and old.get("updated")
            ):
                updated = str(old["updated"])
            else:
                updated = stamp
            entries.append(
                {
                    "folder": name,
                    "repository": repository,
                    "state": state,
                    "updated": updated,
                }
            )
    entries.sort(key=lambda item: (item["updated"], item["folder"]), reverse=True)
    data = {"schema_version": 1, "updated": stamp, "customers": entries}
    os.makedirs(customers_dir, exist_ok=True)
    temp = index_path + ".tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)
        handle.write("\n")
    os.replace(temp, index_path)
    return index_path


def add_customer(request, customers_dir="customers", date=None, now=None):
    """Create or keep one customer folder from one service request."""
    if not isinstance(request, dict):
        raise RequestError("Refused: the service request must be a JSON object.")
    repository = clean_repository_address(
        request.get("repository") or request.get("repo") or ""
    )
    when = date or dt.datetime.now(dt.timezone.utc).date().isoformat()
    try:
        when = dt.date.fromisoformat(when).isoformat()
    except ValueError as error:
        raise RequestError("Refused: date must be YYYY-MM-DD.") from error
    folder = customer_folder(customers_dir, repository)
    existed = os.path.isdir(folder)
    os.makedirs(folder, exist_ok=True)
    readme = os.path.join(folder, "README.md")
    if not os.path.isfile(readme):
        with open(readme, "w", encoding="utf-8") as handle:
            handle.write(readme_text(repository, when))
    state = read_state(folder)
    if not state:
        state = WAITING
        write_state(folder, state)
    refresh_index(customers_dir, changed_folder=folder, now=now)
    return {
        "folder": folder,
        "repository": repository,
        "state": state,
        "created": not existed,
        "readme": readme,
    }


def _write_github_output(outcome):
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        for key in ("folder", "repository", "state"):
            value = str(outcome.get(key) or "").replace("\n", " ")
            handle.write("%s=%s\n" % (key, value))


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Create a customer folder from one stored service request."
    )
    parser.add_argument(
        "request_path",
        nargs="?",
        default="",
        help="JSON file with one stored service request, or - for stdin",
    )
    parser.add_argument(
        "--request",
        dest="request_option",
        default="",
        help="JSON file with one stored service request, or - for stdin",
    )
    parser.add_argument("--repository", default="", help="repository address")
    parser.add_argument("--name", default="", help="customer name for a direct request")
    parser.add_argument("--email", default="", help="customer email for a direct request")
    parser.add_argument("--note", default="", help="note for a direct request")
    parser.add_argument(
        "--customers-dir",
        default="customers",
        help="customer folder root (default: customers)",
    )
    parser.add_argument(
        "--date",
        default=None,
        help="start date as YYYY-MM-DD (default: today in UTC)",
    )
    args = parser.parse_args(argv)

    if args.request_path and args.request_option:
        print("Refused: give one stored request, not two.", file=sys.stderr)
        return 2
    request_path = args.request_option or args.request_path
    try:
        when = args.date or dt.datetime.now(dt.timezone.utc).date().isoformat()
        dt.date.fromisoformat(when)
        if request_path:
            request = load_request(request_path)
        elif args.repository:
            request = {
                "name": args.name,
                "email": args.email,
                "repository": clean_repository_address(args.repository),
                "note": args.note,
            }
        else:
            raise RequestError(
                "Refused: give one stored service request with --request, or --repository."
            )
        outcome = add_customer(request, args.customers_dir, date=when)
    except RequestError as error:
        print(str(error), file=sys.stderr)
        return 2

    print("Repository: %s" % outcome["repository"])
    print("Customer folder: %s" % outcome["folder"])
    print("State: %s" % outcome["state"])
    _write_github_output(outcome)
    return 0


if __name__ == "__main__":
    sys.exit(main())
