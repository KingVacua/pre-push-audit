#!/usr/bin/env python3
"""Check that the public site request payload matches customer intake fields.

Each entry in `config/site_payload.json` names one payload contract:
the public site repo and file, the pinned fixture in this repository, the
intake script, and the intake field constants. This script:

- checks that the pinned fixture header and body match the manifest pin
  (site commit and git blob SHA), so a hand edit of the fixture fails until
  the manifest is updated too;
- compares the payload keys in the fixture with the fields the intake script
  accepts;
- with `--live`, fetches the public site file at its `site_ref` branch and
  fails when it differs from the fixture, so an old fixture is reported
  before the site drift reaches a customer;
- with `--live`, also compares the live payload keys with the intake fields.

Usage:
    python3 scripts/check_site_payload.py
    python3 scripts/check_site_payload.py --contract service-request
    python3 scripts/check_site_payload.py --live
    python3 scripts/check_site_payload.py --site-file ../vacua-site/app/intake.py
    python3 scripts/check_site_payload.py --manifest path/to/site_payload.json

Output: plain lines, one match line per contract, or one line per missing or
extra key. A stale fixture names the site repo, site file, branch and fixture.
A fetch error is reported as `Site payload infrastructure failure:` and never
as a drift line. Exit 0 when every check matches, 1 on a mismatch or stale
fixture, and 2 when a manifest, file or pin cannot be read or parsed or a fetch
fails.

To add another cross-repo payload, add one entry to `contracts` in
`config/site_payload.json`. No new script is needed.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_MANIFEST = os.path.join(ROOT, "config", "site_payload.json")
DEFAULT_SITE_FIXTURE = os.path.join(
    ROOT, "tests", "fixtures", "site_payload", "app_intake.py"
)
DEFAULT_INTAKE = os.path.join(ROOT, "scripts", "add_customer_from_request.py")
LIVE_URL = "https://raw.githubusercontent.com/%s/%s/%s"
FETCH_TIMEOUT = 20
SCHEMA_VERSION = 1
HEX40 = re.compile(r"^[0-9a-f]{40}$")
REPO_NAME = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
CONTRACT_NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")
IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
HEADER_COMMIT = re.compile(
    r"^# Pinned copy of ([^ ]+) ([^ ]+) at site commit ([0-9a-f]{40})\.$"
)
HEADER_BLOB = re.compile(
    r"^# Source blob sha: ([0-9a-f]{40})\. Refresh when the public site changes this payload\.$"
)
MANIFEST_KEYS = {"schema_version", "contracts"}
CONTRACT_REQUIRED = (
    "name",
    "site_repo",
    "site_path",
    "site_ref",
    "event_type",
    "site_commit",
    "site_blob_sha",
    "fixture",
    "intake_script",
    "required_fields",
    "optional_fields",
)
CONTRACT_OPTIONAL = ("description",)


class PayloadError(RuntimeError):
    """A manifest, pin, file or payload source cannot be read or parsed."""


class FetchError(PayloadError):
    """A public file fetch failed; this is an infrastructure failure, not drift."""


def _resolve(root, value):
    if os.path.isabs(value):
        return value
    return os.path.join(root, value)


def _git_blob_sha(data):
    """Return the git blob SHA of bytes, as GitHub shows for a file."""
    header = b"blob %d\0" % len(data)
    return hashlib.sha1(header + data).hexdigest()


def _check_text_field(entry, key, label):
    value = entry.get(key)
    if not isinstance(value, str) or not value.strip():
        raise PayloadError("%s must have a non-empty %s" % (label, key))
    return value.strip()


def _check_relative_path(entry, key, label):
    value = _check_text_field(entry, key, label)
    if value.startswith("/") or "\\" in value or ".." in value.split("/"):
        raise PayloadError(
            "%s %s must be a relative path inside the repository, got %r"
            % (label, key, value)
        )
    return value


def _check_identifier(entry, key, label, optional=False):
    value = entry.get(key)
    if value is None and optional:
        return None
    if not isinstance(value, str) or not IDENTIFIER.match(value):
        raise PayloadError(
            "%s %s must be a Python field constant name, got %r" % (label, key, value)
        )
    return value


def load_manifest(path=DEFAULT_MANIFEST, root=ROOT):
    """Return the validated payload contracts from a manifest file."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except OSError as error:
        raise PayloadError("cannot read manifest %s: %s" % (path, error)) from error
    except json.JSONDecodeError as error:
        raise PayloadError(
            "manifest %s is not valid JSON: %s" % (path, error)
        ) from error
    if not isinstance(data, dict):
        raise PayloadError("manifest %s must be a JSON object" % path)
    unknown = sorted(set(data) - MANIFEST_KEYS)
    if unknown:
        raise PayloadError(
            "manifest %s has unknown keys: %s" % (path, ", ".join(unknown))
        )
    version = data.get("schema_version")
    if version != SCHEMA_VERSION or isinstance(version, bool):
        raise PayloadError(
            "manifest %s schema_version must be %d" % (path, SCHEMA_VERSION)
        )
    raw_contracts = data.get("contracts")
    if not isinstance(raw_contracts, list) or not raw_contracts:
        raise PayloadError("manifest %s must have a non-empty contracts list" % path)
    contracts = []
    names = set()
    for index, entry in enumerate(raw_contracts, 1):
        label = "contract %d in %s" % (index, path)
        if not isinstance(entry, dict):
            raise PayloadError("%s must be a JSON object" % label)
        allowed = set(CONTRACT_REQUIRED) | set(CONTRACT_OPTIONAL)
        unknown = sorted(set(entry) - allowed)
        if unknown:
            raise PayloadError(
                "%s has unknown keys: %s" % (label, ", ".join(unknown))
            )
        missing = [key for key in CONTRACT_REQUIRED if key not in entry]
        if missing:
            raise PayloadError(
                "%s is missing keys: %s" % (label, ", ".join(missing))
            )
        name = _check_text_field(entry, "name", label)
        if not CONTRACT_NAME.match(name):
            raise PayloadError(
                "%s name must use lowercase letters, digits and hyphens, got %r"
                % (label, name)
            )
        if name in names:
            raise PayloadError("manifest %s has duplicate contract name %r" % (path, name))
        names.add(name)
        label = "contract %s in %s" % (name, path)
        description = entry.get("description", "")
        if not isinstance(description, str):
            raise PayloadError("%s description must be a string" % label)
        site_repo = _check_text_field(entry, "site_repo", label)
        if not REPO_NAME.match(site_repo):
            raise PayloadError(
                "%s site_repo must be owner/name, got %r" % (label, site_repo)
            )
        site_path = _check_relative_path(entry, "site_path", label)
        site_ref = _check_text_field(entry, "site_ref", label)
        if any(char.isspace() for char in site_ref):
            raise PayloadError("%s site_ref must not contain spaces" % label)
        event_type = _check_text_field(entry, "event_type", label)
        site_commit = _check_text_field(entry, "site_commit", label)
        if not HEX40.match(site_commit):
            raise PayloadError(
                "%s site_commit must be a 40-character lowercase hex SHA" % label
            )
        site_blob_sha = _check_text_field(entry, "site_blob_sha", label)
        if not HEX40.match(site_blob_sha):
            raise PayloadError(
                "%s site_blob_sha must be a 40-character lowercase hex SHA" % label
            )
        fixture = _check_relative_path(entry, "fixture", label)
        intake_script = _check_relative_path(entry, "intake_script", label)
        required_fields = _check_identifier(entry, "required_fields", label)
        optional_fields = _check_identifier(
            entry, "optional_fields", label, optional=True
        )
        contracts.append(
            {
                "name": name,
                "description": description.strip(),
                "site_repo": site_repo,
                "site_path": site_path,
                "site_ref": site_ref,
                "event_type": event_type,
                "site_commit": site_commit,
                "site_blob_sha": site_blob_sha,
                "fixture": fixture,
                "fixture_path": _resolve(root, fixture),
                "intake_script": intake_script,
                "intake_path": _resolve(root, intake_script),
                "required_fields": required_fields,
                "optional_fields": optional_fields,
            }
        )
    return contracts


def split_fixture(data):
    """Return (commit, repo, path, blob, body bytes) for a pinned fixture."""
    lines = data.splitlines(keepends=True)
    if len(lines) < 3:
        raise PayloadError("fixture has no pinned site header and body")
    try:
        first = lines[0].decode("utf-8").rstrip("\r\n")
        second = lines[1].decode("utf-8").rstrip("\r\n")
    except UnicodeDecodeError as error:
        raise PayloadError("fixture header is not UTF-8") from error
    commit_match = HEADER_COMMIT.match(first)
    blob_match = HEADER_BLOB.match(second)
    if not commit_match or not blob_match:
        raise PayloadError(
            "fixture must start with two pinned header lines naming the site repo, "
            "site path, site commit and source blob sha"
        )
    body = b"".join(lines[2:])
    return (
        commit_match.group(3),
        commit_match.group(1),
        commit_match.group(2),
        blob_match.group(1),
        body,
    )


def validate_fixture(contract):
    """Return fixture body text after checking it matches the manifest pin."""
    path = contract["fixture_path"]
    name = contract["name"]
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError as error:
        raise PayloadError(
            "contract %s cannot read fixture %s: %s"
            % (name, contract["fixture"], error)
        ) from error
    try:
        commit, repo, site_path, header_blob, body = split_fixture(data)
    except PayloadError as error:
        raise PayloadError(
            "contract %s fixture %s: %s" % (name, contract["fixture"], error)
        ) from error
    if (repo, site_path) != (contract["site_repo"], contract["site_path"]):
        raise PayloadError(
            "contract %s fixture %s names %s %s, but the manifest names %s %s"
            % (
                name,
                contract["fixture"],
                repo,
                site_path,
                contract["site_repo"],
                contract["site_path"],
            )
        )
    if commit != contract["site_commit"]:
        raise PayloadError(
            "contract %s fixture %s has site commit %s, but the manifest records %s; "
            "update the fixture header and the manifest together"
            % (name, contract["fixture"], commit, contract["site_commit"])
        )
    body_blob = _git_blob_sha(body)
    if header_blob != contract["site_blob_sha"]:
        raise PayloadError(
            "contract %s fixture %s header has source blob sha %s, but the manifest "
            "records %s; update the fixture header and the manifest together"
            % (name, contract["fixture"], header_blob, contract["site_blob_sha"])
        )
    if body_blob != contract["site_blob_sha"]:
        raise PayloadError(
            "contract %s fixture %s body has git blob sha %s, but the manifest records "
            "%s; a fixture edit must update the header and the manifest together"
            % (name, contract["fixture"], body_blob, contract["site_blob_sha"])
        )
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError as error:
        raise PayloadError(
            "contract %s fixture %s body is not UTF-8" % (name, contract["fixture"])
        ) from error


def _dict_keys(node):
    keys = []
    for key in node.keys:
        if not isinstance(key, ast.Constant) or not isinstance(key.value, str):
            raise PayloadError("site payload mapping has a key that is not a string")
        if key.value not in keys:
            keys.append(key.value)
    return keys


def _assigned_payload_keys(function):
    """Map a local dict name and its added string keys to the key list."""
    assigned = {}
    assignments = [node for node in ast.walk(function) if isinstance(node, ast.Assign)]
    for node in sorted(assignments, key=lambda item: item.lineno):
        if len(node.targets) != 1:
            continue
        target = node.targets[0]
        if isinstance(target, ast.Name) and isinstance(node.value, ast.Dict):
            assigned[target.id] = _dict_keys(node.value)
        elif (
            isinstance(target, ast.Subscript)
            and isinstance(target.value, ast.Name)
            and target.value.id in assigned
            and isinstance(target.slice, ast.Constant)
            and isinstance(target.slice.value, str)
        ):
            key = target.slice.value
            if key not in assigned[target.value.id]:
                assigned[target.value.id].append(key)
    return assigned


def _payload_returns(function):
    """Return (event type or None, payload keys) for payload returns."""
    found = []
    for node in function.body:
        if not isinstance(node, ast.Return) or not isinstance(node.value, ast.Dict):
            continue
        returned = {}
        for key_node, value_node in zip(node.value.keys, node.value.values):
            if isinstance(key_node, ast.Constant) and isinstance(key_node.value, str):
                returned[key_node.value] = value_node
        if "client_payload" not in returned:
            continue
        event = returned.get("event_type")
        event_name = None
        if isinstance(event, ast.Constant) and isinstance(event.value, str):
            event_name = event.value
        found.append((event_name, returned["client_payload"]))
    if not found:
        return []
    assigned = _assigned_payload_keys(function)
    results = []
    for event_name, client in found:
        if isinstance(client, ast.Dict):
            keys = _dict_keys(client)
        elif isinstance(client, ast.Name):
            keys = list(assigned.get(client.id, []))
        else:
            keys = []
        if not keys:
            raise PayloadError("site payload function has no payload keys")
        results.append((event_name, keys))
    return results


def parse_site_payload_keys(text, event_type="service-request", label="site source"):
    """Return the client_payload keys the site intake script sends."""
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        raise PayloadError(
            "%s is not valid Python: %s" % (label, error.msg)
        ) from error
    exact = []
    untyped = []
    other_events = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        for event_name, keys in _payload_returns(node):
            if event_name == event_type:
                exact.append(keys)
            elif event_name is None:
                untyped.append(keys)
            else:
                other_events.append(event_name)
    if exact:
        return exact[0]
    if untyped:
        return untyped[0]
    if other_events:
        raise PayloadError(
            "site event type is %r, expected %r" % (other_events[0], event_type)
        )
    raise PayloadError("no %s payload function found in %s" % (event_type, label))


def read_site_payload_keys(path, event_type="service-request"):
    """Return the client_payload keys from a site source file."""
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError as error:
        raise PayloadError("cannot read site source %s: %s" % (path, error)) from error
    return parse_site_payload_keys(text, event_type, "site source %s" % path)


def _literal_fields(node, name):
    if not isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        raise PayloadError("%s must be a tuple, list or set of field names" % name)
    fields = []
    for item in node.elts:
        if not isinstance(item, ast.Constant) or not isinstance(item.value, str):
            raise PayloadError("%s must hold only string field names" % name)
        if item.value not in fields:
            fields.append(item.value)
    return fields


def read_intake_fields(path, required_name="REQUEST_FIELDS", optional_name=None):
    """Return the request fields the intake script accepts from the site."""
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError as error:
        raise PayloadError("cannot read intake script %s: %s" % (path, error)) from error
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        raise PayloadError(
            "intake script %s is not valid Python: %s" % (path, error.msg)
        ) from error
    names = [required_name]
    if optional_name:
        names.append(optional_name)
    found = {}
    for node in tree.body:
        targets = []
        if isinstance(node, ast.Assign):
            targets = [target for target in node.targets if isinstance(target, ast.Name)]
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            targets = [node.target]
        for target in targets:
            if target.id in names:
                found[target.id] = _literal_fields(node.value, target.id)
    if required_name not in found:
        raise PayloadError(
            "intake script %s has no %s declaration" % (path, required_name)
        )
    if optional_name and optional_name not in found:
        raise PayloadError(
            "intake script %s has no %s declaration" % (path, optional_name)
        )
    fields = list(found[required_name])
    for key in found.get(optional_name, []) if optional_name else []:
        if key not in fields:
            fields.append(key)
    if not fields:
        raise PayloadError("intake script %s has no request fields" % path)
    return fields


def compare_keys(site_keys, intake_fields):
    """Return (missing, extra) keys comparing the site payload to intake."""
    missing = [key for key in intake_fields if key not in site_keys]
    extra = sorted(key for key in site_keys if key not in intake_fields)
    return missing, extra


def fetch_url(url, timeout=FETCH_TIMEOUT):
    """Fetch one public file as bytes. No token is sent."""
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "pre-push-audit-site-payload-check",
            "Accept": "text/plain",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()
    except (urllib.error.URLError, OSError) as error:
        raise FetchError("cannot fetch %s: %s" % (url, error)) from error


def live_url(contract):
    """Return the public raw URL for one contract's site file."""
    return LIVE_URL % (
        contract["site_repo"],
        contract["site_ref"],
        contract["site_path"],
    )


def _report_mismatch(name, missing, extra):
    for key in missing:
        print("Site payload mismatch for %s: missing key: %s." % (name, key))
    for key in extra:
        print("Site payload mismatch for %s: extra key: %s." % (name, key))


def _check_fixture_contract(contract, site_override, intake_override):
    name = contract["name"]
    if site_override:
        site_keys = read_site_payload_keys(site_override, contract["event_type"])
    else:
        fixture_text = validate_fixture(contract)
        site_keys = parse_site_payload_keys(
            fixture_text, contract["event_type"], "fixture %s" % contract["fixture"]
        )
    intake_path = intake_override or contract["intake_path"]
    intake_fields = read_intake_fields(
        intake_path,
        contract["required_fields"],
        contract["optional_fields"],
    )
    missing, extra = compare_keys(site_keys, intake_fields)
    if missing or extra:
        _report_mismatch(name, missing, extra)
        return 1
    print(
        "Site payload matches customer intake for %s: %s."
        % (name, ", ".join(site_keys))
    )
    return 0


def _check_live_contract(contract):
    name = contract["name"]
    validate_fixture(contract)
    url = live_url(contract)
    data = fetch_url(url)
    live_blob = _git_blob_sha(data)
    try:
        live_text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise PayloadError(
            "contract %s public file %s is not UTF-8" % (name, url)
        ) from error
    live_keys = parse_site_payload_keys(
        live_text, contract["event_type"], "public site file %s" % url
    )
    intake_fields = read_intake_fields(
        contract["intake_path"],
        contract["required_fields"],
        contract["optional_fields"],
    )
    code = 0
    if live_blob != contract["site_blob_sha"]:
        print(
            "Site payload fixture stale for %s: public %s %s at %s differs from %s."
            % (
                name,
                contract["site_repo"],
                contract["site_path"],
                contract["site_ref"],
                contract["fixture"],
            )
        )
        code = 1
    else:
        print(
            "Site payload fixture current for %s: public %s %s at %s matches %s."
            % (
                name,
                contract["site_repo"],
                contract["site_path"],
                contract["site_ref"],
                contract["fixture"],
            )
        )
    missing, extra = compare_keys(live_keys, intake_fields)
    if missing or extra:
        _report_mismatch(name, missing, extra)
        return 1
    print(
        "Site payload matches customer intake for %s: %s."
        % (name, ", ".join(live_keys))
    )
    return code


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Compare the public site payload keys with customer intake fields."
    )
    parser.add_argument(
        "--manifest",
        default=DEFAULT_MANIFEST,
        help="path to config/site_payload.json (default: repo manifest)",
    )
    parser.add_argument(
        "--contract",
        default=None,
        help="check only this contract name from the manifest",
    )
    parser.add_argument(
        "--site-file",
        default=None,
        help="check this site source path instead of the pinned fixture",
    )
    parser.add_argument(
        "--intake-file",
        default=None,
        help="check this intake script path instead of the manifest intake script",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="fetch each public site file and fail when the fixture is stale or the live payload mismatches",
    )
    args = parser.parse_args(argv)
    try:
        contracts = load_manifest(args.manifest)
    except PayloadError as error:
        print("Site payload check failed: %s." % error)
        return 2
    if args.contract:
        contracts = [item for item in contracts if item["name"] == args.contract]
        if not contracts:
            print(
                "Site payload check failed: manifest %s has no contract named %r."
                % (args.manifest, args.contract)
            )
            return 2
    if args.live and (args.site_file or args.intake_file):
        print(
            "Site payload check failed: --live uses the manifest fixture and intake "
            "script; remove --site-file or --intake-file."
        )
        return 2
    if (args.site_file or args.intake_file) and len(contracts) != 1:
        print(
            "Site payload check failed: --site-file and --intake-file need one "
            "contract; add --contract <name>."
        )
        return 2
    site_override = args.site_file
    intake_override = args.intake_file
    code = 0
    for contract in contracts:
        try:
            if args.live:
                result = _check_live_contract(contract)
            else:
                result = _check_fixture_contract(
                    contract, site_override, intake_override
                )
        except FetchError as error:
            message = str(error)
            if not message.startswith("contract %s" % contract["name"]):
                message = "contract %s %s" % (contract["name"], message)
            print("Site payload infrastructure failure: %s." % message)
            result = 2
        except PayloadError as error:
            message = str(error)
            if not message.startswith("contract %s" % contract["name"]):
                message = "contract %s %s" % (contract["name"], message)
            print("Site payload check failed: %s." % message)
            result = 2
        code = max(code, result)
    return code


if __name__ == "__main__":
    sys.exit(main())
