#!/usr/bin/env python3
"""Check that the public site's service-request payload matches intake fields.

The site `KingVacua/vacua-site` sends a `repository_dispatch` event of type
`service-request` from `app/intake.py`. This script reads the payload keys from
that file, or from the pinned fixture saved in this repository, and compares
them with the request fields declared by `scripts/add_customer_from_request.py`.

Usage:
    python3 scripts/check_site_payload.py
    python3 scripts/check_site_payload.py --site-file ../vacua-site/app/intake.py

Output: one plain line on a match, or one plain line per missing or extra key
on a mismatch. Exit 0 on a match, 1 on a mismatch, and 2 when a file cannot be
read or has no service-request payload.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import ast
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_SITE_FIXTURE = os.path.join(
    ROOT, "tests", "fixtures", "site_payload", "app_intake.py"
)
DEFAULT_INTAKE = os.path.join(ROOT, "scripts", "add_customer_from_request.py")
EVENT_TYPE = "service-request"
REQUEST_FIELDS = "REQUEST_FIELDS"
OPTIONAL_REQUEST_FIELDS = "OPTIONAL_REQUEST_FIELDS"


class PayloadError(RuntimeError):
    """The script or payload source cannot be read or has no payload keys."""


def _read_source(path, label):
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError as error:
        raise PayloadError("cannot read %s: %s" % (label, error)) from error
    try:
        return ast.parse(text)
    except SyntaxError as error:
        raise PayloadError("%s is not valid Python: %s" % (label, error.msg)) from error


def _dict_keys(node):
    keys = []
    for key in node.keys:
        if not isinstance(key, ast.Constant) or not isinstance(key.value, str):
            raise PayloadError("site payload mapping has a key that is not a string")
        if key.value not in keys:
            keys.append(key.value)
    return keys


def _payload_keys_in_function(function):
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
        if (
            isinstance(event, ast.Constant)
            and isinstance(event.value, str)
            and event.value != EVENT_TYPE
        ):
            raise PayloadError(
                "site event type is %r, expected %r" % (event.value, EVENT_TYPE)
            )
        client = returned["client_payload"]
        if isinstance(client, ast.Dict):
            keys = _dict_keys(client)
        elif isinstance(client, ast.Name):
            keys = list(assigned.get(client.id, []))
        else:
            keys = []
        if not keys:
            raise PayloadError("site payload function has no payload keys")
        return keys
    return None


def read_site_payload_keys(path):
    """Return the client_payload keys the site's intake script sends."""
    tree = _read_source(path, "site source")
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            keys = _payload_keys_in_function(node)
            if keys is not None:
                return keys
    raise PayloadError("no service-request payload function found in site source")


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


def read_intake_fields(path):
    """Return the request fields the intake script accepts from the site."""
    tree = _read_source(path, "intake script")
    found = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id in (
                REQUEST_FIELDS,
                OPTIONAL_REQUEST_FIELDS,
            ):
                found[target.id] = _literal_fields(node.value, target.id)
    if REQUEST_FIELDS not in found:
        raise PayloadError("intake script has no %s declaration" % REQUEST_FIELDS)
    fields = list(found[REQUEST_FIELDS])
    for key in found.get(OPTIONAL_REQUEST_FIELDS, []):
        if key not in fields:
            fields.append(key)
    if not fields:
        raise PayloadError("intake script has no request fields")
    return fields


def compare_keys(site_keys, intake_fields):
    """Return (missing, extra) keys comparing the site payload to intake."""
    missing = [key for key in intake_fields if key not in site_keys]
    extra = sorted(key for key in site_keys if key not in intake_fields)
    return missing, extra


def check(site_file=DEFAULT_SITE_FIXTURE, intake_file=DEFAULT_INTAKE):
    """Return (site keys, intake fields, missing keys, extra keys)."""
    site_keys = read_site_payload_keys(site_file)
    intake_fields = read_intake_fields(intake_file)
    missing, extra = compare_keys(site_keys, intake_fields)
    return site_keys, intake_fields, missing, extra


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Compare the site service-request payload keys with intake fields."
    )
    parser.add_argument(
        "--site-file",
        default=DEFAULT_SITE_FIXTURE,
        help="path to vacua-site app/intake.py or a pinned fixture",
    )
    parser.add_argument(
        "--intake-file",
        default=DEFAULT_INTAKE,
        help="path to scripts/add_customer_from_request.py or a fixture",
    )
    args = parser.parse_args(argv)
    try:
        site_keys, _intake_fields, missing, extra = check(args.site_file, args.intake_file)
    except PayloadError as error:
        print("Site payload check failed: %s." % error)
        return 2
    if not missing and not extra:
        print("Site payload matches customer intake: %s." % ", ".join(site_keys))
        return 0
    for key in missing:
        print("Site payload mismatch: missing key: %s." % key)
    for key in extra:
        print("Site payload mismatch: extra key: %s." % key)
    return 1


if __name__ == "__main__":
    sys.exit(main())
