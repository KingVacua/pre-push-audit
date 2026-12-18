#!/usr/bin/env python3
"""Run the real intake dispatch once when the token is set.

Usage:
    python3 scripts/intake_live_check.py

The check is off by default. When VACUA_INTAKE_TOKEN is unset or empty, it
prints one plain line and exits 0. When the token is set, it posts one
repository_dispatch event of type service-request to KingVacua/pre-push-audit
with a clearly marked rehearsal email and an EXAMPLE- repository. It prints
only the HTTP status and exits 0 on a 2xx status.

It refuses any other target repository, any email that is not a marked
rehearsal email at example.invalid, and any repository that is not marked
EXAMPLE-. It never prints the token.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request

ALLOWED_REPO = "KingVacua/pre-push-audit"
TOKEN_ENV = "VACUA_INTAKE_TOKEN"
EVENT_TYPE = "service-request"
REHEARSAL_EMAIL = "intake-rehearsal@example.invalid"
REHEARSAL_REPOSITORY = "EXAMPLE-intake/EXAMPLE-live-check"
REHEARSAL_NAME = "Intake Live Check Rehearsal"
REHEARSAL_NOTE = "Rehearsal from intake_live_check. No customer folder expected."
SITE_REFERENCE_ID = "intake-live-check"
API_VERSION = "2022-11-28"
TIMEOUT_SECONDS = 20
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def is_rehearsal_email(value):
    """True only for a marked rehearsal address at example.invalid."""
    email = str(value or "").strip().lower()
    if not EMAIL_RE.fullmatch(email):
        return False
    local, _, domain = email.partition("@")
    if domain != "example.invalid":
        return False
    return "rehearsal" in local


def is_rehearsal_repository(value):
    """True only for an EXAMPLE- repository that creates no customer folder."""
    text = str(value or "").strip()
    if text.count("/") != 1:
        return False
    owner, name = text.split("/", 1)
    if not owner or not name:
        return False
    return owner.upper().startswith("EXAMPLE-")


def build_payload(email=REHEARSAL_EMAIL, repository=REHEARSAL_REPOSITORY):
    """Build one marked service-request payload for the live dispatch."""
    return {
        "event_type": EVENT_TYPE,
        "client_payload": {
            "name": REHEARSAL_NAME,
            "email": str(email or "").strip().lower(),
            "repository": str(repository or "").strip(),
            "note": REHEARSAL_NOTE,
            "site_reference_id": SITE_REFERENCE_ID,
        },
    }


def default_sender(url, data, headers, timeout=TIMEOUT_SECONDS):
    """Post one request and return only its HTTP status."""
    request = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = getattr(response, "status", None)
            if status is None:
                status = response.getcode()
            return int(status)
    except urllib.error.HTTPError as error:
        return int(error.code)


def post_dispatch(token, payload, sender=None):
    """Post one dispatch and return its HTTP status."""
    sender = sender or default_sender
    data = json.dumps(payload).encode("utf-8")
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": "Bearer %s" % token,
        "Content-Type": "application/json",
        "User-Agent": "kingvacua-intake-live-check",
        "X-GitHub-Api-Version": API_VERSION,
    }
    url = "https://api.github.com/repos/%s/dispatches" % ALLOWED_REPO
    return int(sender(url, data, headers, TIMEOUT_SECONDS))


def main(argv=None, sender=None):
    parser = argparse.ArgumentParser(
        description="Post one marked intake dispatch when VACUA_INTAKE_TOKEN is set."
    )
    parser.add_argument(
        "--repo",
        default=ALLOWED_REPO,
        help="target repository (only KingVacua/pre-push-audit is allowed)",
    )
    parser.add_argument(
        "--email",
        default=REHEARSAL_EMAIL,
        help="marked rehearsal email at example.invalid",
    )
    parser.add_argument(
        "--repository",
        default=REHEARSAL_REPOSITORY,
        help="marked EXAMPLE- rehearsal repository in the payload",
    )
    args = parser.parse_args(argv)

    token = os.environ.get(TOKEN_ENV, "").strip()
    if not token:
        print("Intake live check is off: VACUA_INTAKE_TOKEN is not set.")
        return 0

    if args.repo != ALLOWED_REPO:
        print(
            "Refused: intake live check only targets %s." % ALLOWED_REPO,
            file=sys.stderr,
        )
        return 2

    email = args.email.strip().lower()
    if not is_rehearsal_email(email):
        print(
            "Refused: intake live check needs a marked rehearsal email, not a real customer email.",
            file=sys.stderr,
        )
        return 2

    repository = args.repository.strip()
    if not is_rehearsal_repository(repository):
        print(
            "Refused: intake live check needs an EXAMPLE- rehearsal repository, not a real customer repository.",
            file=sys.stderr,
        )
        return 2

    payload = build_payload(email=email, repository=repository)
    try:
        status = post_dispatch(token, payload, sender=sender)
    except Exception as error:  # noqa: BLE001 - never print a token or response body
        print(
            "Intake live check failed: no HTTP status (%s)." % type(error).__name__,
            file=sys.stderr,
        )
        return 1
    print("Intake live check: HTTP %d." % status)
    return 0 if 200 <= status < 300 else 1


if __name__ == "__main__":
    sys.exit(main())
