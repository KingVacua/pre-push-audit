# Pinned copy of KingVacua/vacua-site app/intake.py at site commit 9da0150182dd7166d4bbebde043f5c567e65a2a5.
# Source blob sha: 75ca4f3468300bf1be540e840ad9e7c74d3a91f5. Refresh when the public site changes this payload.
"""Send one service request dispatch to the checker repository.

The token comes from ``VACUA_INTAKE_TOKEN``. When that value is empty, intake
is off: no network call is made and one plain line is logged. The repository
comes from ``VACUA_INTAKE_REPO`` and defaults to
``KingVacua/pre-push-audit``.

The dispatch goes to the GitHub API at ``repos/<repo>/dispatches`` with event
type ``service-request``. The token is sent only in the Authorization header.
It is never written to a log line, an error message or a URL. A failure or
timeout logs one plain warning and never reaches the visitor.
"""
from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request

TIMEOUT = 10
DEFAULT_REPO = "KingVacua/pre-push-audit"

logger = logging.getLogger(__name__)


def token() -> str:
    return os.environ.get("VACUA_INTAKE_TOKEN", "").strip()


def repo() -> str:
    return (
        os.environ.get("VACUA_INTAKE_REPO", "KingVacua/pre-push-audit").strip()
        or "KingVacua/pre-push-audit"
    )


def configured() -> bool:
    """True when the intake token and target repository are set."""
    return bool(token() and repo())


def dispatch_url() -> str:
    return "https://api.github.com/repos/%s/dispatches" % repo()


def _payload(
    name: str,
    email: str,
    repository: str,
    note: str,
    site_reference_id=None,
) -> dict:
    fields = {
        "name": name,
        "email": email,
        "repository": repository,
        "note": note,
    }
    if site_reference_id not in (None, ""):
        fields["site_reference_id"] = str(site_reference_id)
    return {
        "event_type": "service-request",
        "client_payload": fields,
    }


def _code_text(value) -> str:
    """Return an HTTP status code as digits only, or an empty string."""
    try:
        return str(int(value))
    except (TypeError, ValueError):
        return ""


def send_request_outcome(
    name: str,
    email: str,
    repository: str,
    note: str = "",
    site_reference_id=None,
) -> tuple[str, str]:
    """Send one dispatch and return (state, HTTP status code).

    State is "sent", "off" when the token is not set, or "failed". The code is
    digits only for an HTTP error, and empty when there is no HTTP status.
    """
    secret = token()
    if not secret:
        logger.warning("service request intake is off")
        return "off", ""
    try:
        request = urllib.request.Request(
            dispatch_url(),
            data=json.dumps(
                _payload(name, email, repository, note, site_reference_id)
            ).encode("utf-8"),
            method="POST",
            headers={
                "Authorization": "Bearer " + secret,
                "Accept": "application/vnd.github+json",
                "Content-Type": "application/json",
                "User-Agent": "vacua-site-intake",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            status = int(getattr(response, "status", 204) or 204)
    except urllib.error.HTTPError as error:
        code = _code_text(getattr(error, "code", None))
        logger.warning(
            "service request intake failed: status %s",
            code or "unknown",
        )
        return "failed", code
    except TimeoutError:
        logger.warning("service request intake failed: timeout")
        return "failed", ""
    except urllib.error.URLError as error:
        if isinstance(getattr(error, "reason", None), TimeoutError):
            logger.warning("service request intake failed: timeout")
        else:
            logger.warning("service request intake failed: status unknown")
        return "failed", ""
    except Exception:
        logger.warning("service request intake failed: status unknown")
        return "failed", ""
    if status >= 300:
        code = _code_text(status)
        logger.warning("service request intake failed: status %s", code or status)
        return "failed", code
    return "sent", ""


def send_request(
    name: str,
    email: str,
    repository: str,
    note: str = "",
    site_reference_id=None,
) -> bool:
    """Send one dispatch. Return True on success and False on any failure."""
    state, _code = send_request_outcome(
        name, email, repository, note, site_reference_id=site_reference_id
    )
    return state == "sent"
