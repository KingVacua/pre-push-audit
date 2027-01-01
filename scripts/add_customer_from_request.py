#!/usr/bin/env python3
"""Turn one stored service request into a customer folder.

Usage:
    python3 scripts/add_customer_from_request.py --request request.json
    python3 scripts/add_customer_from_request.py --repository owner/repo

The request is one JSON object with the required keys `email` and `repository`,
like one stored row from the vacua-site service request form. The `name`,
`note` and `site_reference_id` keys are optional, and their values may be
empty. A missing required key or an unknown key is refused with one plain line
naming the key. The repository
address may be a GitHub URL, an `owner/repo` value, a URL with a trailing
slash, or a URL ending in `.git`.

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
import report_safety as safety

PRICE_LINE = "$19.77 per month"
MAX_NAME_LENGTH = 200
MAX_NOTE_LENGTH = 2000
MAX_EMAIL_LENGTH = 254
MAX_SITE_REFERENCE_LENGTH = 200
EMAIL_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
)
STATE_FILE = "state.txt"
INDEX_FILE = "index.json"
WAITING = "waiting for a first report"
NEEDS_ACCESS = "needs access"
READY = "ready to send"
STATES = (WAITING, NEEDS_ACCESS, READY)
# Service request contract with the public site. The site sends the form
# fields; email and repository are required, while name, note and
# site_reference_id are optional and may be empty.
REQUEST_FIELDS = ("email", "repository")
OPTIONAL_REQUEST_FIELDS = ("name", "note", "site_reference_id")
EXAMPLE_PREFIX = "EXAMPLE-"
REPOSITORY_LINE = re.compile(r"(?m)^-\s*Repository:\s*(.*?)\s*$")


class RequestError(RuntimeError):
    """The service request or address cannot be used."""


TEST_DIR_NAMES = ("test", "tests", "__tests__", "spec", "specs")
TEST_FILE_PREFIXES = ("test_",)
TEST_FILE_SUFFIXES = (
    "_test.py",
    "_test.go",
    ".test.py",
    ".spec.py",
    ".test.js",
    ".test.ts",
    ".spec.js",
    ".spec.ts",
    ".bats",
)
TEST_CONFIG_NAMES = (
    "pytest.ini",
    "tox.ini",
    "jest.config.js",
    "jest.config.ts",
    "vitest.config.ts",
)


def _one_line(value):
    return " ".join(str(value or "").split())


def _reason(error):
    return _one_line(error) or type(error).__name__


def validate_email(value):
    """Return a lower-case plain email address, or refuse one clear line."""
    raw = str(value or "")
    if "\r" in raw or "\n" in raw:
        raise RequestError("Refused: email must be one plain address.")
    email = raw.strip().lower()
    if not email:
        return ""
    if len(email) > MAX_EMAIL_LENGTH or not EMAIL_RE.fullmatch(email):
        raise RequestError("Refused: email must be one plain address.")
    local, _, domain = email.partition("@")
    if (
        len(local) > 64
        or local.startswith(".")
        or local.endswith(".")
        or ".." in local
        or ".." in domain
    ):
        raise RequestError("Refused: email must be one plain address.")
    return email


def _index_entries(customers_dir):
    path = os.path.join(customers_dir, INDEX_FILE)
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError, TypeError):
        return []
    if not isinstance(data, dict):
        return []
    entries = data.get("customers")
    return entries if isinstance(entries, list) else []


def is_indexed(customers_dir, repository):
    """True when the customer index already has an entry for this repository."""
    folder = customer_scan.report_slug(repository)
    for item in _index_entries(customers_dir):
        if not isinstance(item, dict):
            continue
        if str(item.get("repository") or "").casefold() == str(repository).casefold():
            return True
        if str(item.get("folder") or "").casefold() == folder.casefold():
            return True
    return False


def _existing_folder_name(customers_dir, repository):
    """Return an existing folder name for this repository, or an empty string."""
    wanted_repo = clean_repository_address(repository).casefold()
    wanted_folder = customer_scan.report_slug(repository).casefold()
    for item in _index_entries(customers_dir):
        if not isinstance(item, dict):
            continue
        folder = str(item.get("folder") or "")
        if not folder or folder in (".", "..") or os.path.basename(folder) != folder:
            continue
        same_repo = str(item.get("repository") or "").casefold() == wanted_repo
        if same_repo or folder.casefold() == wanted_folder:
            if os.path.isdir(os.path.join(customers_dir, folder)):
                return folder
    return ""


def _workflow_files(client, repository):
    try:
        listing = client.get(
            "/repos/%s/contents/.github/workflows" % repository
        )
    except Exception:  # noqa: BLE001 - a missing workflow folder means no workflows
        return []
    if not isinstance(listing, list):
        return []
    files = []
    for item in listing:
        if not isinstance(item, dict):
            continue
        if item.get("type") not in (None, "file"):
            continue
        path = str(item.get("path") or item.get("name") or "")
        if path.endswith((".yml", ".yaml")):
            files.append(path)
    return files


def _repository_paths(client, repository):
    paths = []
    try:
        data = client.get("/repos/%s/git/trees/HEAD?recursive=1" % repository)
    except Exception:  # noqa: BLE001 - fall back to the root listing below
        data = None
    if isinstance(data, dict) and isinstance(data.get("tree"), list):
        paths = [
            str(item.get("path") or "")
            for item in data["tree"]
            if isinstance(item, dict)
        ]
    if paths:
        return paths
    try:
        listing = client.get("/repos/%s/contents" % repository)
    except Exception:  # noqa: BLE001 - missing listing means no tests found
        listing = None
    if isinstance(listing, list):
        paths = [
            str(item.get("path") or item.get("name") or "")
            for item in listing
            if isinstance(item, dict)
        ]
    return paths


def _has_test_suite(paths):
    for raw in paths:
        path = str(raw or "").replace("\\", "/").strip("/").lower()
        if not path:
            continue
        parts = path.split("/")
        if any(part in TEST_DIR_NAMES for part in parts):
            return True
        name = parts[-1]
        if name.startswith(TEST_FILE_PREFIXES):
            return True
        if name.endswith(TEST_FILE_SUFFIXES):
            return True
        if name in TEST_CONFIG_NAMES:
            return True
    return False


def validate_repository(client, repository):
    """Refuse a repository with no public Actions workflows or no test suite."""
    if client is None:
        raise RequestError("Refused: repository check needs a GitHub client.")
    try:
        meta = client.get("/repos/%s" % repository)
    except Exception as error:  # noqa: BLE001 - one clear refusal line
        raise RequestError(
            "Refused: %s was not found or is not public." % repository
        ) from error
    if not isinstance(meta, dict):
        raise RequestError(
            "Refused: %s was not found or is not public." % repository
        )
    if meta.get("private") is True:
        raise RequestError(
            "Refused: %s is private. The service reads public repositories only."
            % repository
        )
    if meta.get("has_actions") is False or meta.get("actions_enabled") is False:
        raise RequestError(
            "Refused: %s has no Actions enabled." % repository
        )
    if not _workflow_files(client, repository):
        raise RequestError(
            "Refused: %s has no Actions workflows." % repository
        )
    if not _has_test_suite(_repository_paths(client, repository)):
        raise RequestError(
            "Refused: %s has no test suite." % repository
        )
    return meta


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
    if os.path.islink(path):
        raise RequestError("Refused: %s is a symlink; refusing to read it." % path)
    try:
        text = safety.read_text(path, label=path, allow_empty=False)
    except ValueError as error:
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


def validate_request_keys(data):
    """Refuse a request with a missing required key or an unknown key."""
    if not isinstance(data, dict):
        raise RequestError("Refused: the service request must be a JSON object.")
    allowed = set(REQUEST_FIELDS) | set(OPTIONAL_REQUEST_FIELDS)
    missing = [key for key in REQUEST_FIELDS if key not in data]
    extra = sorted(key for key in data if key not in allowed)
    if missing and extra:
        raise RequestError(
            "Refused: service request has missing key: %s and extra key: %s."
            % (", ".join(missing), ", ".join(extra))
        )
    if missing:
        if len(missing) == 1:
            raise RequestError(
                "Refused: service request is missing required key: %s."
                % missing[0]
            )
        raise RequestError(
            "Refused: service request is missing required keys: %s."
            % ", ".join(missing)
        )
    if extra:
        if len(extra) == 1:
            raise RequestError(
                "Refused: service request has extra key: %s." % extra[0]
            )
        raise RequestError(
            "Refused: service request has extra keys: %s." % ", ".join(extra)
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
    validate_request_keys(data)
    repository = data.get("repository") or ""
    cleaned = clean_repository_address(repository)
    slug = customer_scan.report_slug(cleaned)
    if slug.upper().startswith(EXAMPLE_PREFIX):
        raise RequestError(
            "Refused: customer folder %s starts with EXAMPLE- and is reserved for the example customer."
            % slug
        )
    name = str(data.get("name") or "").strip()
    if len(name) > MAX_NAME_LENGTH:
        raise RequestError(
            "Refused: name is longer than %d characters." % MAX_NAME_LENGTH
        )
    email = validate_email(data.get("email"))
    note = str(data.get("note") or "").strip()
    if len(note) > MAX_NOTE_LENGTH:
        raise RequestError(
            "Refused: note is longer than %d characters." % MAX_NOTE_LENGTH
        )
    reference = str(data.get("site_reference_id") or "").strip()
    if len(reference) > MAX_SITE_REFERENCE_LENGTH:
        raise RequestError(
            "Refused: site_reference_id is longer than %d characters."
            % MAX_SITE_REFERENCE_LENGTH
        )
    return {
        "name": name,
        "email": email,
        "repository": cleaned,
        "note": note,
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
            entry = {
                "folder": name,
                "repository": repository,
                "state": state,
                "updated": updated,
            }
            if old.get("demo") is True:
                entry["demo"] = True
            entries.append(entry)
    entries.sort(key=lambda item: (item["updated"], item["folder"]), reverse=True)
    data = {"schema_version": 1, "updated": stamp, "customers": entries}
    os.makedirs(customers_dir, exist_ok=True)
    temp = index_path + ".tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)
        handle.write("\n")
    os.replace(temp, index_path)
    return index_path


def add_customer(
    request,
    customers_dir="customers",
    date=None,
    now=None,
    client=None,
    validate_repository_check=False,
    refuse_existing=False,
):
    """Create or keep one customer folder from one service request."""
    if not isinstance(request, dict):
        raise RequestError("Refused: the service request must be a JSON object.")
    repository = clean_repository_address(
        request.get("repository") or request.get("repo") or ""
    )
    name = str(request.get("name") or "").strip()
    if len(name) > MAX_NAME_LENGTH:
        raise RequestError(
            "Refused: name is longer than %d characters." % MAX_NAME_LENGTH
        )
    email = validate_email(request.get("email"))
    note = str(request.get("note") or "").strip()
    if len(note) > MAX_NOTE_LENGTH:
        raise RequestError(
            "Refused: note is longer than %d characters." % MAX_NOTE_LENGTH
        )
    reference = str(request.get("site_reference_id") or "").strip()
    if len(reference) > MAX_SITE_REFERENCE_LENGTH:
        raise RequestError(
            "Refused: site_reference_id is longer than %d characters."
            % MAX_SITE_REFERENCE_LENGTH
        )
    when = date or dt.datetime.now(dt.timezone.utc).date().isoformat()
    try:
        when = dt.date.fromisoformat(when).isoformat()
    except ValueError as error:
        raise RequestError("Refused: date must be YYYY-MM-DD.") from error
    folder = customer_folder(customers_dir, repository)
    existing_folder = _existing_folder_name(customers_dir, repository)
    if refuse_existing and (existing_folder or is_indexed(customers_dir, repository)):
        raise RequestError(
            "Refused: %s already has customer folder %s in the index."
            % (
                repository,
                existing_folder or customer_scan.report_slug(repository),
            )
        )
    if existing_folder:
        folder = os.path.join(customers_dir, existing_folder)
    if validate_repository_check or client is not None:
        validate_repository(client, repository)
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
        created = "true" if outcome.get("created") else "false"
        handle.write("created=%s\n" % created)


def main(argv=None, client=None):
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
    parser.add_argument(
        "--validate-repository",
        action="store_true",
        help="check the repository is public, has Actions workflows, and has a test suite before creating the folder",
    )
    parser.add_argument(
        "--refuse-existing",
        action="store_true",
        help="refuse a repository that already has a folder in the index",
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
        if args.validate_repository and client is None:
            import customer_dispatch

            client = customer_dispatch.Client()
        outcome = add_customer(
            request,
            args.customers_dir,
            date=when,
            client=client,
            validate_repository_check=args.validate_repository,
            refuse_existing=args.refuse_existing,
        )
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
