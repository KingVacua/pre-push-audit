# Pinned copy of KingVacua/vacua-site app/intake.py at site commit df000ea6a499011f96836cac330cff8040205b86.
# Source blob sha: a1aa3112354cb894546beb4d50001d92c87e299d. Refresh when the public site changes this payload.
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
import re
import urllib.error
import urllib.request

from app import limits

TIMEOUT = 10
DEFAULT_REPO = "KingVacua/pre-push-audit"
MAX_TOKEN_LENGTH = 4096
MAX_REPO_LENGTH = 200
MAX_SITE_REFERENCE_LENGTH = 19
MAX_SITE_REFERENCE = 9223372036854775807
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
REPOSITORY_RE = re.compile(r"^(?:https?://)?[^\s/]+/\S+$")

logger = logging.getLogger(__name__)


def _token_setting() -> tuple[str, str]:
    raw = os.environ.get("VACUA_INTAKE_TOKEN", "")
    if not isinstance(raw, str):
        return "", "bad"
    value = raw.strip()
    if not value:
        return "", "off"
    if len(value) > MAX_TOKEN_LENGTH:
        return "", "bad"
    if any(ord(char) < 33 or ord(char) == 127 for char in value):
        return "", "bad"
    if not value.isascii():
        return "", "bad"
    return value, "ok"


def token() -> str:
    value, state = _token_setting()
    return value if state == "ok" else ""


def _repo_setting() -> tuple[str, str]:
    raw = os.environ.get("VACUA_INTAKE_REPO", "KingVacua/pre-push-audit")
    if not isinstance(raw, str):
        return "", "bad"
    value = raw.strip()
    if not value:
        return DEFAULT_REPO, "ok"
    if len(value) > MAX_REPO_LENGTH or not REPO_RE.match(value):
        return "", "bad"
    if any(part in (".", "..") for part in value.split("/")):
        return "", "bad"
    return value, "ok"


def repo() -> str:
    value, state = _repo_setting()
    return value if state == "ok" else ""


def configured() -> bool:
    """True when the intake token and target repository are set and safe."""
    return bool(token() and repo())


def dispatch_url() -> str:
    name = repo()
    if not name:
        return ""
    return "https://api.github.com/repos/%s/dispatches" % name


def _clean_field(value, max_length: int, required: bool, allow_newlines: bool) -> str:
    if not isinstance(value, str):
        raise ValueError("service request fields are not valid")
    if len(value) > max_length:
        raise ValueError("service request fields are not valid")
    for char in value:
        if char == "\x00" or char == "\x7f":
            raise ValueError("service request fields are not valid")
        if ord(char) < 32 and not (allow_newlines and char in "\n\r\t"):
            raise ValueError("service request fields are not valid")
    clean = value.strip()
    if required and not clean:
        raise ValueError("service request fields are not valid")
    return clean


def _clean_site_reference(value) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("service request fields are not valid")
    if isinstance(value, int):
        if value < 1 or value > MAX_SITE_REFERENCE:
            raise ValueError("service request fields are not valid")
        return str(value)
    if isinstance(value, str):
        clean = value.strip()
        if (
            not clean.isascii()
            or not clean.isdigit()
            or len(clean) > MAX_SITE_REFERENCE_LENGTH
            or clean.startswith("0")
        ):
            raise ValueError("service request fields are not valid")
        number = int(clean)
        if number < 1 or number > MAX_SITE_REFERENCE:
            raise ValueError("service request fields are not valid")
        return str(number)
    raise ValueError("service request fields are not valid")


def _payload(
    name: str,
    email: str,
    repository: str,
    note: str,
    site_reference_id=None,
) -> dict:
    clean_name = _clean_field(
        name, limits.REQUEST_NAME_MAX_LENGTH, required=True, allow_newlines=False
    )
    clean_email = _clean_field(
        email, limits.REQUEST_EMAIL_MAX_LENGTH, required=True, allow_newlines=False
    )
    clean_repository = _clean_field(
        repository,
        limits.REQUEST_REPOSITORY_MAX_LENGTH,
        required=True,
        allow_newlines=False,
    )
    clean_note = _clean_field(
        note, limits.REQUEST_NOTE_MAX_LENGTH, required=False, allow_newlines=True
    )
    if not EMAIL_RE.match(clean_email):
        raise ValueError("service request fields are not valid")
    if not REPOSITORY_RE.match(clean_repository):
        raise ValueError("service request fields are not valid")
    fields = {
        "name": clean_name,
        "email": clean_email,
        "repository": clean_repository,
        "note": clean_note,
    }
    reference = _clean_site_reference(site_reference_id)
    if reference is not None:
        fields["site_reference_id"] = reference
    return {
        "event_type": "service-request",
        "client_payload": fields,
    }


def _code_text(value) -> str:
    """Return an HTTP status code as 3 digits only, or an empty string."""
    if isinstance(value, bool):
        return ""
    if isinstance(value, int):
        number = value
    elif isinstance(value, str):
        clean = value.strip()
        if not clean.isascii() or not clean.isdigit() or len(clean) > 3:
            return ""
        number = int(clean)
    else:
        return ""
    if number < 100 or number > 999:
        return ""
    return str(number)


def _response_status(response) -> int | None:
    if not hasattr(response, "status"):
        return 204
    value = getattr(response, "status")
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        clean = value.strip()
        if clean.isascii() and clean.isdigit() and len(clean) <= 3:
            return int(clean)
    return None


def _log_failed(code: str = "") -> None:
    if code:
        logger.warning("service request intake failed: status %s", code)
    else:
        logger.warning("service request intake failed: status unknown")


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
    secret, secret_state = _token_setting()
    if secret_state == "off":
        logger.warning("service request intake is off")
        return "off", ""
    if secret_state != "ok":
        logger.warning("service request intake failed: bad token setting")
        return "failed", ""
    repo_name, repo_state = _repo_setting()
    if repo_state != "ok":
        logger.warning("service request intake failed: bad repository setting")
        return "failed", ""
    try:
        payload = _payload(name, email, repository, note, site_reference_id)
        data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, OverflowError):
        logger.warning("service request intake failed: bad request fields")
        return "failed", ""
    url = "https://api.github.com/repos/%s/dispatches" % repo_name
    try:
        request = urllib.request.Request(
            url,
            data=data,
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
            status = _response_status(response)
    except urllib.error.HTTPError as error:
        code = _code_text(getattr(error, "code", None))
        _log_failed(code)
        return "failed", code
    except TimeoutError:
        logger.warning("service request intake failed: timeout")
        return "failed", ""
    except urllib.error.URLError as error:
        if isinstance(getattr(error, "reason", None), TimeoutError):
            logger.warning("service request intake failed: timeout")
        else:
            _log_failed()
        return "failed", ""
    except Exception:
        _log_failed()
        return "failed", ""
    if status is None:
        _log_failed()
        return "failed", ""
    if 200 <= status < 300:
        return "sent", ""
    code = _code_text(status)
    _log_failed(code)
    return "failed", code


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
