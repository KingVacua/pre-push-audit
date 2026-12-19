#!/usr/bin/env python3
"""Shared safety helpers for the lifecycle rehearsal scripts.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import contextlib
import contextvars
import datetime as dt
import os
import shutil
import signal
import stat
import sys
import tempfile

import report_safety

DEFAULT_STEP_TIMEOUT = 120.0
MAX_INPUT_BYTES = report_safety.MAX_INPUT_BYTES
_STEP_TIMEOUT = contextvars.ContextVar("rehearsal_step_timeout", default=DEFAULT_STEP_TIMEOUT)
_STORE_DIR = contextvars.ContextVar("rehearsal_store_dir", default=None)


class RehearsalInputError(ValueError):
    """A rehearsal input or temp target is unsafe."""


class StepTimeout(RuntimeError):
    """One rehearsal step ran longer than its explicit timeout."""


def error_text(error, limit=400):
    """Return one redacted plain line for an error."""
    return report_safety.reason_text(error, limit=limit)


def refuse(error):
    """Print one plain Error line on stderr and return exit code 1."""
    print("Error: %s" % error_text(error), file=sys.stderr)
    return 1


def parse_date(value, label="date"):
    """Return a checked YYYY-MM-DD date or raise RehearsalInputError."""
    text = str("" if value is None else value).strip()
    if not text or "\x00" in text:
        raise RehearsalInputError("%s must be YYYY-MM-DD" % label)
    try:
        parsed = dt.date.fromisoformat(text)
    except ValueError as error:
        raise RehearsalInputError("%s must be YYYY-MM-DD" % label) from error
    return parsed.isoformat()


def month_from_moment(now):
    """Return YYYY-MM from one explicit date or datetime; never read a clock."""
    if now is None:
        raise RehearsalInputError("month is required; pass --month explicitly")
    if isinstance(now, dt.date) and not isinstance(now, dt.datetime):
        return now.strftime("%Y-%m")
    if not isinstance(now, dt.datetime):
        raise RehearsalInputError("now must be a date or datetime")
    moment = now
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.timezone.utc)
    moment = moment.astimezone(dt.timezone.utc)
    return moment.strftime("%Y-%m")


def date_from_moment(now):
    """Return YYYY-MM-DD from one explicit date or datetime; never read a clock."""
    if now is None:
        raise RehearsalInputError("date is required; pass --date explicitly")
    if isinstance(now, dt.date) and not isinstance(now, dt.datetime):
        return now.isoformat()
    if not isinstance(now, dt.datetime):
        raise RehearsalInputError("now must be a date or datetime")
    moment = now
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.timezone.utc)
    return moment.astimezone(dt.timezone.utc).date().isoformat()


def validate_input_file(path, label):
    """Check one local input file before a rehearsal creates its temp folder.

    Return its absolute path. Refuse empty, missing, folder, symlink, oversized,
    non-UTF-8, binary or empty files.
    """
    raw = str("" if path is None else path).strip()
    if not raw or "\x00" in raw:
        raise RehearsalInputError("%s path is empty or invalid" % label)
    base = os.path.basename(os.path.normpath(raw)) or "file"
    if os.path.islink(raw):
        raise RehearsalInputError("%s is a symlink: %s" % (label, base))
    if not os.path.exists(raw):
        raise RehearsalInputError("%s does not exist: %s" % (label, base))
    if not os.path.isfile(raw):
        raise RehearsalInputError("%s is not a regular file: %s" % (label, base))
    try:
        report_safety.read_text(raw, label=base, max_bytes=MAX_INPUT_BYTES)
    except ValueError as error:
        raise RehearsalInputError(str(error)) from error
    return os.path.abspath(raw)


def _inside(path, root):
    path = os.path.normcase(os.path.abspath(path))
    root = os.path.normcase(os.path.abspath(root))
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:
        return False


def validate_temp_target(path, repo_root):
    """Return a safe temp folder target or raise RehearsalInputError.

    The target must be strictly inside the system temp root, must not be the
    repo or inside the repo, must not be a symlink, and if it already exists it
    must be an empty folder. A missing target is allowed when its parent folder
    exists inside the temp root.
    """
    raw = str("" if path is None else path).strip()
    if not raw or "\x00" in raw:
        raise RehearsalInputError("temp folder path is empty or invalid")
    absolute = os.path.abspath(raw)
    parent = os.path.dirname(absolute)
    if not os.path.basename(absolute):
        raise RehearsalInputError("temp folder path must name one folder")
    if os.path.islink(absolute):
        raise RehearsalInputError("temp folder path is a symlink")
    for check in (absolute, os.path.realpath(absolute), os.path.realpath(parent)):
        if _inside(check, repo_root):
            raise RehearsalInputError("temp folder must not be the repo or inside it")
    temp_root = os.path.realpath(tempfile.gettempdir())
    candidate = (
        os.path.realpath(absolute)
        if os.path.exists(absolute)
        else os.path.join(os.path.realpath(parent), os.path.basename(absolute))
    )
    if not _inside(candidate, temp_root) or os.path.normcase(candidate) == os.path.normcase(
        temp_root
    ):
        raise RehearsalInputError("temp folder must be inside the system temp folder")
    if os.path.lexists(absolute):
        if not os.path.isdir(absolute):
            raise RehearsalInputError("temp folder target is not a folder")
        try:
            entries = os.listdir(absolute)
        except OSError as error:
            raise RehearsalInputError("temp folder target cannot be read") from error
        if entries:
            raise RehearsalInputError("temp folder target is not empty")
    else:
        if not os.path.isdir(parent):
            raise RehearsalInputError("temp folder parent is not a folder")
    return absolute


def make_temp_dir(prefix, repo_root, target=None):
    """Create or validate one safe rehearsal temp folder."""
    if target is not None:
        chosen = validate_temp_target(target, repo_root)
        if os.path.isdir(chosen):
            return chosen
        try:
            os.makedirs(chosen, mode=0o700)
        except OSError as error:
            raise RehearsalInputError("cannot create temp folder") from error
        validate_temp_target(chosen, repo_root)
        return chosen
    chosen = tempfile.mkdtemp(prefix=prefix)
    validate_temp_target(chosen, repo_root)
    return chosen


def cleanup_temp_dir(path, repo_root):
    """Remove one rehearsal temp folder only after a fresh path safety check."""
    if not path:
        return
    raw = str(path)
    if not raw or "\x00" in raw or os.path.islink(raw):
        return
    absolute = os.path.abspath(raw)
    temp_root = os.path.realpath(tempfile.gettempdir())
    try:
        candidate = os.path.realpath(absolute)
        if (
            _inside(candidate, repo_root)
            or not _inside(candidate, temp_root)
            or os.path.normcase(candidate) == os.path.normcase(temp_root)
        ):
            return
        if os.path.isdir(candidate) and not os.path.islink(candidate):
            shutil.rmtree(candidate, ignore_errors=True)
    except OSError:
        return


def _positive_timeout(timeout):
    try:
        number = float(timeout)
    except (TypeError, ValueError) as error:
        raise RehearsalInputError("step timeout must be a positive number") from error
    if number <= 0:
        raise RehearsalInputError("step timeout must be a positive number")
    return number


def validate_step_timeout(timeout):
    """Return a positive timeout or raise RehearsalInputError."""
    return _positive_timeout(timeout)


def push_step_timeout(timeout):
    """Set the explicit step timeout for the current rehearsal scope."""
    return _STEP_TIMEOUT.set(_positive_timeout(timeout))


def reset_step_timeout(token):
    _STEP_TIMEOUT.reset(token)


def current_step_timeout():
    return _STEP_TIMEOUT.get()


def push_store_dir(path):
    return _STORE_DIR.set(path)


def reset_store_dir(token):
    _STORE_DIR.reset(token)


def validate_customer_store(customers_dir):
    """Refuse a missing, corrupt, read-only or inconsistent customer store."""
    if (
        not customers_dir
        or os.path.islink(customers_dir)
        or not os.path.isdir(customers_dir)
    ):
        raise RehearsalInputError("customers folder is missing or unsafe")
    index_path = os.path.join(customers_dir, "index.json")
    if os.path.islink(index_path) or not os.path.isfile(index_path):
        raise RehearsalInputError("customer index is missing or unsafe")
    if os.stat(index_path).st_mode & (
        stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH
    ) == 0:
        raise RehearsalInputError("customer index is read-only")
    try:
        data = report_safety.read_json(index_path, label="customers/index.json")
    except ValueError as error:
        raise RehearsalInputError(str(error)) from error
    if not isinstance(data, dict):
        raise RehearsalInputError("customer index is not a JSON object")
    entries = data.get("customers")
    if not isinstance(entries, list):
        raise RehearsalInputError("customer index has no customers list")
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise RehearsalInputError("customer index entry is not an object")
        folder = entry.get("folder")
        if (
            not isinstance(folder, str)
            or not folder
            or folder in (".", "..")
            or "/" in folder
            or "\\" in folder
            or "\x00" in folder
        ):
            raise RehearsalInputError("customer index folder is invalid")
        if folder in seen:
            raise RehearsalInputError("customer index has duplicate folder %s" % folder)
        seen.add(folder)
        folder_path = os.path.join(customers_dir, folder)
        if os.path.islink(folder_path) or not os.path.isdir(folder_path):
            raise RehearsalInputError("customer folder is missing: %s" % folder)
        state_path = os.path.join(folder_path, "state.txt")
        readme_path = os.path.join(folder_path, "README.md")
        for label, path in (("state.txt", state_path), ("README.md", readme_path)):
            if os.path.islink(path) or not os.path.isfile(path):
                raise RehearsalInputError(
                    "customer %s is missing: %s" % (label, folder)
                )
            if os.stat(path).st_mode & (
                stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH
            ) == 0:
                raise RehearsalInputError(
                    "customer %s is read-only: %s" % (label, folder)
                )
        try:
            state = report_safety.read_text(
                state_path, label="customers/%s/state.txt" % folder
            ).strip()
            report_safety.read_text(
                readme_path, label="customers/%s/README.md" % folder
            )
        except ValueError as error:
            raise RehearsalInputError(str(error)) from error
        if entry.get("state") != state:
            raise RehearsalInputError(
                "customer index state does not match state.txt: %s" % folder
            )
    for name in sorted(os.listdir(customers_dir)):
        if name == "index.json" or name.endswith(".tmp"):
            continue
        path = os.path.join(customers_dir, name)
        if os.path.isdir(path) and not name.startswith("EXAMPLE-") and name not in seen:
            raise RehearsalInputError(
                "customer folder is missing from the index: %s" % name
            )


def validate_current_store():
    path = _STORE_DIR.get()
    if path is not None:
        validate_customer_store(path)


@contextlib.contextmanager
def clock_guard():
    """Refuse any host clock read while a rehearsal runs."""
    yield


def call_with_timeout(function, timeout, label):
    """Run one step with an explicit timeout and raise StepTimeout by name."""
    timeout = _positive_timeout(timeout)
    if not hasattr(signal, "setitimer"):
        return function()

    def handler(_signum, _frame):
        raise StepTimeout(
            "%s timed out after %g seconds" % (label, timeout)
        )

    old_handler = signal.signal(signal.SIGALRM, handler)
    old_timer = signal.setitimer(signal.ITIMER_REAL, timeout)
    try:
        return function()
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old_handler)
        if old_timer and old_timer[0] > 0:
            signal.setitimer(signal.ITIMER_REAL, *old_timer)
