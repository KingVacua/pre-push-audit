#!/usr/bin/env python3
"""Shared safety helpers for the report and issue scripts.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile

MAX_INPUT_BYTES = 1024 * 1024
MAX_TEXT_LIMIT = 400

REPO_RE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}$"
)
OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
SHA_RE = re.compile(r"^(?:[0-9a-fA-F]{7,40}|unknown)$")
EMAIL_RE = re.compile(
    r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+"
)
TOKEN_RE = re.compile(
    r"(?i)\b(?:gh[pousr]_[A-Za-z0-9_]{8,}|github_pat_[A-Za-z0-9_]{8,}|"
    r"github_pat_[A-Za-z0-9_]+|gh[pousr]_[A-Za-z0-9]+)\b"
)
BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}")
SECRET_RE = re.compile(
    r"(?i)\b(?:token|password|passwd|secret|api[_-]?key|authorization)"
    r"\s*[:=]\s*[^\s,;]+"
)
URL_RE = re.compile(r"(?i)\bhttps?://[^\s<>()\"']+")
LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
TAG_RE = re.compile(r"<[^>]*>")
MENTION_RE = re.compile(r"(?<![\w/])@[A-Za-z0-9][A-Za-z0-9-]{0,38}")
UNIX_PATH_RE = re.compile(
    r"(?<![\w:/])/(?:home|tmp|workspace|Users|root|var|etc|opt|private|mnt|srv|usr)/[^\s)\"']+"
)
WIN_PATH_RE = re.compile(r"\b[A-Za-z]:\\[^\s)\"']+")
CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class PlainArgumentParser(argparse.ArgumentParser):
    """Argument parser whose errors become one plain Error line."""

    def error(self, message):
        raise ValueError(short_text(message, 240))


def one_line(value, limit=MAX_TEXT_LIMIT):
    """Collapse text to one bounded line."""
    return short_text(value, limit)


def short_text(value, limit=160):
    text = " ".join(str("" if value is None else value).split())
    text = CONTROL_RE.sub("", text)
    if len(text) > limit:
        text = text[: max(0, limit - 3)].rstrip() + "..."
    return text


def reason_text(error, limit=300):
    """One short plain line that says why something failed."""
    text = " ".join(str(error or "").split())
    text = redact(text)
    if len(text) > limit:
        text = text[: max(0, limit - 3)].rstrip() + "..."
    return text or type(error).__name__


def redact(value):
    """Remove secrets, emails, mentions and private paths from one line."""
    text = str("" if value is None else value)
    text = CONTROL_RE.sub("", text)
    text = TAG_RE.sub(" ", text)
    text = LINK_RE.sub(r"\1", text)
    text = URL_RE.sub("[link]", text)
    text = EMAIL_RE.sub("[email]", text)
    text = TOKEN_RE.sub("[redacted]", text)
    text = BEARER_RE.sub("[redacted]", text)
    text = SECRET_RE.sub("[redacted]", text)
    text = UNIX_PATH_RE.sub("[path]", text)
    text = WIN_PATH_RE.sub("[path]", text)
    text = MENTION_RE.sub("[mention]", text)
    text = text.replace("`", "'")
    text = " ".join(text.split())
    return text


def safe_text(value, limit=MAX_TEXT_LIMIT):
    """One safe line for an issue body, comment or report field."""
    text = redact(one_line(value, limit=max(limit, 400)))
    if len(text) > limit:
        text = text[: max(0, limit - 3)].rstrip() + "..."
    return text


def safe_title(value, limit=256):
    """One safe title or workflow name."""
    return safe_text(value, limit=min(limit, 120))


def read_text(path, label=None, max_bytes=MAX_INPUT_BYTES, allow_empty=False):
    """Read one regular UTF-8 file with a size cap; raise ValueError plainly."""
    label = label or str(path)
    if not os.path.lexists(path):
        raise ValueError("%s does not exist" % label)
    if not os.path.isfile(path):
        raise ValueError("%s is not a regular file" % label)
    try:
        with open(path, "rb") as handle:
            raw = handle.read(max_bytes + 1)
    except OSError as error:
        raise ValueError(
            "%s cannot be read (%s)" % (label, error.strerror or error)
        ) from error
    if len(raw) > max_bytes:
        raise ValueError(
            "%s is larger than the %d-byte size limit" % (label, max_bytes)
        )
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError("%s is not valid UTF-8 text" % label) from error
    if "\x00" in text:
        raise ValueError("%s is not plain text" % label)
    if not allow_empty and not text.strip():
        raise ValueError("%s is empty" % label)
    return text


def read_json(path, label=None, max_bytes=MAX_INPUT_BYTES):
    """Read one JSON file safely."""
    label = label or str(path)
    text = read_text(path, label, max_bytes=max_bytes)
    try:
        return json.loads(text)
    except ValueError as error:
        raise ValueError("%s is not valid JSON (%s)" % (label, error)) from error


def validate_repo_name(value, label="repository"):
    """Return a safe owner/name value or raise one plain reason."""
    text = str(value or "").strip()
    if (
        not text
        or len(text) > 140
        or ".." in text
        or "\\" in text
        or not REPO_RE.fullmatch(text)
        or text.split("/", 1)[1] in (".", "..")
    ):
        raise ValueError("%s must be written as owner/repo" % label)
    return text


def validate_owner(value, label="owner"):
    text = str(value or "").strip()
    if not text or not OWNER_RE.fullmatch(text):
        raise ValueError("%s must be a GitHub owner name" % label)
    return text


def positive_id(value, label="id"):
    """Return a positive integer id or raise one plain reason."""
    if isinstance(value, bool):
        raise ValueError("%s must be a positive integer" % label)
    if isinstance(value, int):
        number = value
    elif isinstance(value, str):
        text = value.strip()
        if not text or len(text) > 20 or not text.isdigit():
            raise ValueError("%s must be a positive integer" % label)
        number = int(text)
    else:
        raise ValueError("%s must be a positive integer" % label)
    if number <= 0 or number > 10 ** 18:
        raise ValueError("%s must be a positive integer" % label)
    return number


def validate_sha(value, label="commit", allow_empty=False):
    text = str(value or "").strip()
    if not text and allow_empty:
        return ""
    if not SHA_RE.fullmatch(text):
        raise ValueError("%s must be a 7 to 40 character hex commit or unknown" % label)
    return text.lower() if text.lower() != "unknown" else "unknown"


def same_path(left, right):
    """True when two paths point at the same file or target."""
    left_abs = os.path.abspath(left)
    right_abs = os.path.abspath(right)
    if os.path.realpath(left_abs) == os.path.realpath(right_abs):
        return True
    return left_abs == right_abs


def ensure_distinct(paths, label="output"):
    """Refuse output paths that overwrite inputs or each other."""
    seen = []
    for role, path in paths:
        if not path:
            continue
        for other_role, other_path in seen:
            if same_path(path, other_path):
                raise ValueError(
                    "%s paths must not be the same: %s and %s both use %s"
                    % (label, other_role, role, os.path.basename(str(path)))
                )
        seen.append((role, path))


def write_text_atomic(path, text, label=None, root=None):
    """Write one file in its requested path with a same-folder atomic replace."""
    label = label or str(path)
    target = os.path.abspath(path)
    if os.path.islink(target):
        raise ValueError("%s is a symlink; refusing to write" % label)
    if os.path.isdir(target):
        raise ValueError("%s is a directory, not a file" % label)
    parent = os.path.dirname(target) or "."
    if root is not None:
        root_real = os.path.realpath(os.path.abspath(root))
        parent_real = os.path.realpath(parent)
        try:
            inside = os.path.commonpath([root_real, parent_real]) == root_real
        except ValueError:
            inside = False
        if not inside:
            raise ValueError("%s resolves outside the requested folder" % label)
    os.makedirs(parent, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".tmp-", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(temp, target)
    except Exception:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise


def append_text_atomic(path, text, label=None, max_existing=4 * MAX_INPUT_BYTES):
    """Append to one file without following a symlink or leaving a partial write."""
    label = label or str(path)
    target = os.path.abspath(path)
    if os.path.islink(target):
        raise ValueError("%s is a symlink; refusing to write" % label)
    if os.path.isdir(target):
        raise ValueError("%s is a directory, not a file" % label)
    existing = ""
    if os.path.exists(target):
        try:
            with open(target, "rb") as handle:
                raw = handle.read(max_existing + 1)
        except OSError as error:
            raise ValueError(
                "%s cannot be read (%s)" % (label, error.strerror or error)
            ) from error
        if len(raw) > max_existing:
            raise ValueError("%s is larger than the append size limit" % label)
        try:
            existing = raw.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError("%s is not valid UTF-8 text" % label) from error
    write_text_atomic(target, existing + text, label=label)
