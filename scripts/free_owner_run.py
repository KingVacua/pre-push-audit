#!/usr/bin/env python3
"""Run one free public audit for a repository owner.

The free run is the real room result, not a teaser. It runs the same checks
as the paid sandbox room on the current default branch head of one public
repository and prints every finding with what failed, the cause in plain words
and the smallest fix. It never cuts the list down.

The free run treats the repository as untrusted input. It only parses files
from a bounded, symlink-free copy of the checkout. It never runs repository
code, build files, tests or scripts from the audited repository.

The gate keeps the free path honest:

- public repositories only;
- one free run per repository family in 24 hours, keyed by the numeric
  upstream repository id found through the fork parent chain;
- one total cap and one per-account cap per Minneapolis day so one person
  cannot fill the day with many repositories;
- a rolling 7-day window for each repository family and each account so a
  midnight reset cannot refill the caps;
- hard repository, file, tree and time limits from `config/free-owner-run.json`;
- a clear `Refused:` message on any limit; a refusal is never a pass.

Each completed free run, including an empty repository run, appends one
hash-chained JSON line to the record store. The line holds the repository,
repository id, family id, account, commit (or the `no-commit` marker),
Minneapolis date, result, counter and the exact UTC time. A refusal also
appends a record line with the `refused` marker and a short reason code, and
never writes a report. The store never holds repository code.

Plain Python 3. No third-party packages are imported here.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request

import check_workflows
import customer_sandbox
import intelligent_defusion
import product_protections

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_CONFIG_PATH = os.path.join(ROOT, "config", "free-owner-run.json")
DEFAULT_STORE_PATH = os.path.join(ROOT, "free-runs", "audit.jsonl")
DEFAULT_OUT_DIR = "free-report"
DEFAULT_DAILY_CAP = 10
DEFAULT_ACCOUNT_DAILY_CAP = 2
DEFAULT_FAMILY_WEEKLY_CAP = 15
DEFAULT_ACCOUNT_WEEKLY_CAP = 6
NO_COMMIT_MARKER = "no-commit"
NO_RUN_MARKER = "not-run"
MAX_FORK_CHAIN = 20
DEFAULT_LIMITS = {
    "max_repo_kb": 102400,
    "max_file_bytes": 1048576,
    "max_total_bytes": 20971520,
    "max_files": 5000,
    "max_tree_depth": 32,
    "wall_seconds": 120,
    "step_seconds": 60,
}
REPO_COOLDOWN = dt.timedelta(hours=24)
WEEK_WINDOW = dt.timedelta(days=7)
REPORT_FILENAME = "free-report.md"
GENESIS_HASH = "0" * 64

WATCH_FAIL_LINE = (
    "The paid watch checks this repository every month and keeps these causes from coming back."
)
WATCH_PASS_LINE = (
    "The paid watch checks this repository every month so causes do not come back."
)
PUBLIC_ONLY_MESSAGE = (
    "Refused: %s is private or not public. The free run accepts public repositories only."
)

_RECORD_FIELDS = (
    "time_minneapolis",
    "time_utc",
    "repo_id",
    "repository",
    "commit",
    "date",
    "result",
    "counter",
    "day_count",
    "prev_hash",
    "hash",
)
_COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
_RECORD_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
REFUSAL_REASON_CODES = frozenset(
    (
        "family_24h",
        "daily_cap",
        "account_daily_cap",
        "family_weekly_cap",
        "account_weekly_cap",
        "bad_record_time",
    )
)
_RUN_LOCKS = {}
_RUN_LOCKS_GUARD = threading.Lock()


class FreeRunRefused(RuntimeError):
    """The free run was refused by the gate. A refusal is never a pass."""

    def __init__(self, message, reason_code=None):
        super().__init__(message)
        self.reason_code = reason_code


class FreeRunStoreError(ValueError):
    """The append-only free run record store is missing a valid chain."""


class FreeRunEmptyRepository(RuntimeError):
    """The public repository has no commit on its default branch."""


def load_config(path=None):
    """Read and validate every free run setting."""
    config_path = path or DEFAULT_CONFIG_PATH
    try:
        with open(config_path, encoding="utf-8") as handle:
            payload = json.load(handle)
    except OSError as error:
        raise FreeRunRefused(
            "Refused: free run settings could not be read: %s" % config_path
        ) from error
    except ValueError as error:
        raise FreeRunRefused(
            "Refused: free run settings are not valid JSON: %s" % config_path
        ) from error
    if not isinstance(payload, dict):
        raise FreeRunRefused("Refused: free run settings must be a JSON object.")
    config = {}
    for key in (
        "daily_cap",
        "account_daily_cap",
        "family_weekly_cap",
        "account_weekly_cap",
    ) + tuple(DEFAULT_LIMITS):
        value = payload.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise FreeRunRefused(
                "Refused: free run %s must be a positive integer." % key
            )
        config[key] = value
    return config


def _now_utc(value=None):
    """Return an aware UTC time from None, a datetime or an ISO string."""
    return product_protections.as_utc(value)


def parse_repository(value):
    """Return owner and name for an owner/repo value or raise FreeRunRefused."""
    try:
        owner, name = customer_sandbox.parse_repository(value)
    except ValueError as error:
        raise FreeRunRefused("Refused: %s" % error) from error
    return owner, name


def fetch_repository_metadata(repo, opener=None):
    """Read public repository metadata with no token.

    A 404 is treated as private or not public so a private repository is
    always refused with the public-only reason.
    """
    owner, name = parse_repository(repo)
    full_name = "%s/%s" % (owner, name)
    url = "https://api.github.com/repos/%s" % urllib.parse.quote(full_name, safe="/")
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "kingvacua-free-owner-run",
            "Accept": "application/vnd.github+json",
        },
    )
    open_url = opener or urllib.request.urlopen
    try:
        with open_url(request, timeout=10) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return {
                "full_name": full_name,
                "id": None,
                "private": True,
                "default_branch": None,
                "not_found": True,
            }
        raise FreeRunRefused(
            "Refused: could not check whether %s is public (HTTP %d)."
            % (full_name, error.code)
        ) from error
    except Exception as error:  # noqa: BLE001 - keep the refusal message clear
        raise FreeRunRefused(
            "Refused: could not check whether %s is public: %s" % (full_name, error)
        ) from error
    if not isinstance(payload, dict):
        raise FreeRunRefused("Refused: could not confirm that %s is public." % full_name)
    repo_id = payload.get("id")
    if isinstance(repo_id, bool) or not isinstance(repo_id, int) or repo_id < 1:
        repo_id = None
    size = payload.get("size")
    if isinstance(size, bool) or not isinstance(size, int) or size < 0:
        size = 0
    parent = payload.get("parent")
    parent_ref = None
    if isinstance(parent, dict):
        parent_id = parent.get("id")
        parent_name = str(parent.get("full_name") or "").strip()
        if (
            not isinstance(parent_id, bool)
            and isinstance(parent_id, int)
            and parent_id >= 1
            and parent_name
        ):
            parent_ref = {"id": parent_id, "full_name": parent_name}
    return {
        "full_name": str(payload.get("full_name") or full_name),
        "id": repo_id,
        "private": bool(payload.get("private")),
        "archived": bool(payload.get("archived")),
        "size": size,
        "default_branch": str(payload.get("default_branch") or "").strip() or None,
        "fork": bool(payload.get("fork")),
        "parent": parent_ref,
    }


def check_public_repository(repo, metadata_lookup=None):
    """Refuse a private or unconfirmed repository with the public-only reason."""
    owner, name = parse_repository(repo)
    full_name = "%s/%s" % (owner, name)
    lookup = metadata_lookup or fetch_repository_metadata
    meta = lookup(full_name)
    if not isinstance(meta, dict) or meta.get("private") or not meta.get("id"):
        raise FreeRunRefused(PUBLIC_ONLY_MESSAGE % full_name)
    if not meta.get("default_branch") and not (meta.get("size") == 0):
        raise FreeRunRefused(
            "Refused: could not confirm the default branch for %s." % full_name
        )
    return meta


def resolve_repository_family(full_name, meta, metadata_lookup=None):
    """Return the upstream root repository for a repository and its forks.

    A fork is matched through the GitHub fork parent chain, never by its
    name. The root repository id is the family key for the 24-hour rule.
    A fork whose parent chain cannot be confirmed is refused.
    """
    lookup = metadata_lookup or fetch_repository_metadata
    current = meta
    current_name = str(meta.get("full_name") or full_name)
    is_fork = bool(meta.get("fork"))
    if not is_fork:
        return {
            "id": meta.get("id"),
            "repository": current_name,
            "is_fork": False,
        }
    seen = {meta.get("id")}
    for _ in range(MAX_FORK_CHAIN):
        parent = current.get("parent")
        parent_id = parent.get("id") if isinstance(parent, dict) else None
        parent_name = str(parent.get("full_name") or "").strip() if isinstance(parent, dict) else ""
        if (
            isinstance(parent_id, bool)
            or not isinstance(parent_id, int)
            or parent_id < 1
            or not parent_name
        ):
            raise FreeRunRefused(
                "Refused: could not confirm the upstream repository for fork %s."
                % full_name
            )
        if parent_id in seen:
            raise FreeRunRefused(
                "Refused: the fork parent chain for %s has a loop." % full_name
            )
        try:
            parent_meta = lookup(parent_name)
        except FreeRunRefused:
            raise
        except Exception as error:  # noqa: BLE001 - keep the refusal message clear
            raise FreeRunRefused(
                "Refused: could not confirm the upstream repository for fork %s: %s"
                % (full_name, error)
            ) from error
        if (
            not isinstance(parent_meta, dict)
            or parent_meta.get("private")
            or not isinstance(parent_meta.get("id"), int)
            or isinstance(parent_meta.get("id"), bool)
            or parent_meta.get("id") < 1
        ):
            raise FreeRunRefused(
                "Refused: could not confirm the upstream repository for fork %s."
                % full_name
            )
        if parent_meta.get("id") != parent_id:
            raise FreeRunRefused(
                "Refused: the fork parent chain for %s changed while it was checked."
                % full_name
            )
        parent_full_name = str(parent_meta.get("full_name") or parent_name)
        if not parent_meta.get("fork"):
            return {
                "id": parent_meta["id"],
                "repository": parent_full_name,
                "is_fork": True,
            }
        seen.add(parent_meta["id"])
        current = parent_meta
        current_name = parent_full_name
    raise FreeRunRefused(
        "Refused: the fork parent chain for %s is longer than %d steps."
        % (full_name, MAX_FORK_CHAIN)
    )


def fetch_default_branch_head(repo, default_branch, opener=None):
    """Read the current default branch head commit SHA with no token."""
    owner, name = parse_repository(repo)
    full_name = "%s/%s" % (owner, name)
    branch = str(default_branch or "").strip()
    if not branch:
        raise FreeRunRefused("Refused: default branch is missing for %s." % full_name)
    url = "https://api.github.com/repos/%s/commits/%s" % (
        urllib.parse.quote(full_name, safe="/"),
        urllib.parse.quote(branch, safe=""),
    )
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "kingvacua-free-owner-run",
            "Accept": "application/vnd.github+json",
        },
    )
    open_url = opener or urllib.request.urlopen
    try:
        with open_url(request, timeout=10) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        if error.code in (404, 409):
            raise FreeRunEmptyRepository(
                "%s has no commit on its default branch" % full_name
            ) from error
        raise FreeRunRefused(
            "Refused: could not read the default branch head for %s (HTTP %d)."
            % (full_name, error.code)
        ) from error
    except Exception as error:  # noqa: BLE001 - keep the refusal message clear
        raise FreeRunRefused(
            "Refused: could not read the default branch head for %s: %s"
            % (full_name, error)
        ) from error
    sha = str(payload.get("sha") if isinstance(payload, dict) else "").strip().lower()
    if not _COMMIT_RE.fullmatch(sha):
        raise FreeRunRefused(
            "Refused: the default branch head for %s is not a full commit SHA."
            % full_name
        )
    return sha


def _record_hash(record):
    body = {key: value for key, value in record.items() if key != "hash"}
    payload = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def verify_free_run_stream(path):
    """Verify every line and hash link in the append-only record stream.

    Returns every line, including refusal records. Allowed run records form
    the main hash chain. A refusal line links to the last allowed record and
    does not move that chain, so an allowed record after it keeps the same
    link and counter as before.
    """
    if not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8") as handle:
            lines = handle.readlines()
    except OSError as error:
        raise FreeRunStoreError("record store cannot be read: %s" % error) from error
    expected_prev = GENESIS_HASH
    records = []
    for number, line in enumerate(lines, 1):
        if not line.strip():
            raise FreeRunStoreError("record store line %d is empty" % number)
        try:
            record = json.loads(line)
        except ValueError as error:
            raise FreeRunStoreError(
                "record store line %d is not valid JSON" % number
            ) from error
        if not isinstance(record, dict):
            raise FreeRunStoreError("record store line %d is not a JSON object" % number)
        for key in _RECORD_FIELDS:
            if key not in record:
                raise FreeRunStoreError(
                    "record store line %d is missing %s" % (number, key)
                )
        date_text = record.get("date")
        if not isinstance(date_text, str) or not _RECORD_DATE_RE.fullmatch(date_text.strip()):
            raise FreeRunStoreError(
                "record store line %d has no valid date" % number
            )
        try:
            _record_time(record)
        except (TypeError, ValueError) as error:
            raise FreeRunStoreError(
                "record store line %d has a bad UTC time" % number
            ) from error
        refused = record.get("refused")
        if refused is not None and refused is not True:
            raise FreeRunStoreError(
                "record store line %d has a bad refused marker" % number
            )
        if refused is True:
            reason = record.get("reason_code")
            if (
                record.get("result") != "refused"
                or record.get("commit") != NO_RUN_MARKER
                or not isinstance(reason, str)
                or reason not in REFUSAL_REASON_CODES
            ):
                raise FreeRunStoreError(
                    "record store line %d has a bad refusal marker or reason" % number
                )
        else:
            commit_text = record.get("commit")
            if (
                record.get("result") not in ("pass", "fail")
                or "reason_code" in record
                or (
                    commit_text != NO_COMMIT_MARKER
                    and not (
                        isinstance(commit_text, str)
                        and _COMMIT_RE.fullmatch(commit_text)
                    )
                )
            ):
                raise FreeRunStoreError(
                    "record store line %d has a bad allowed result or commit" % number
                )
        if record.get("prev_hash") != expected_prev:
            raise FreeRunStoreError(
                "record store line %d does not link to the line before it" % number
            )
        actual = str(record.get("hash") or "")
        if actual != _record_hash(record):
            raise FreeRunStoreError(
                "record store line %d hash does not match its content" % number
            )
        if refused is True:
            records.append(record)
            continue
        expected_prev = actual
        records.append(record)
    return records


def verify_free_run_store(path):
    """Verify the stream and return completed run records only."""
    return [
        record
        for record in verify_free_run_stream(path)
        if not record.get("refused")
    ]


def _read_stream(path):
    try:
        return verify_free_run_stream(path)
    except FreeRunStoreError as error:
        raise FreeRunRefused(
            "Refused: free run record store could not be verified: %s" % error
        ) from error


def _read_records(path):
    try:
        return verify_free_run_store(path)
    except FreeRunStoreError as error:
        raise FreeRunRefused(
            "Refused: free run record store could not be verified: %s" % error
        ) from error


def _thread_lock_for(store_path):
    key = os.path.realpath(os.path.abspath(store_path))
    with _RUN_LOCKS_GUARD:
        lock = _RUN_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _RUN_LOCKS[key] = lock
        return lock


@contextlib.contextmanager
def _store_lock(store_path):
    """Serialize gate checks and record appends across threads and processes."""
    lock = _thread_lock_for(store_path)
    with lock:
        key = os.path.realpath(os.path.abspath(store_path))
        lock_path = os.path.join(
            tempfile.gettempdir(),
            "free-run-store-%s.lock" % hashlib.sha256(key.encode("utf-8")).hexdigest()[:16],
        )
        folder = os.path.dirname(lock_path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        with open(lock_path, "a+", encoding="utf-8") as handle:
            try:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            except (ImportError, OSError):
                pass
            try:
                yield
            finally:
                try:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                except (ImportError, OSError):
                    pass


def _local_date(moment):
    return moment.astimezone(product_protections.MINNEAPOLIS_TZ).date().isoformat()


def _record_time(record):
    text = str(record.get("time_utc") or "")
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    moment = dt.datetime.fromisoformat(text)
    if moment.tzinfo is None:
        raise ValueError("UTC time has no timezone")
    return moment.astimezone(dt.timezone.utc)


def _record_account(record):
    account = record.get("account")
    if isinstance(account, str) and account.strip():
        return account.strip().lower()
    repository = str(record.get("repository") or "")
    if "/" in repository:
        return repository.split("/", 1)[0].lower()
    return ""


def _run_identity(record):
    """Return one stable fallback key for a run."""
    run_id = record.get("run_id")
    if isinstance(run_id, str) and run_id.strip():
        return ("run_id", run_id.strip())
    return (
        "record",
        str(record.get("time_utc") or ""),
        record.get("repo_id"),
        str(record.get("repository") or "").lower(),
        str(record.get("commit") or ""),
        record.get("family_id", record.get("repo_id")),
        _record_account(record),
    )


def _run_keys(record):
    """Return all keys that can identify one run for duplicate checks."""
    keys = [
        (
            "record",
            str(record.get("time_utc") or ""),
            record.get("repo_id"),
            str(record.get("repository") or "").lower(),
            str(record.get("commit") or ""),
            record.get("family_id", record.get("repo_id")),
            _record_account(record),
        )
    ]
    run_id = record.get("run_id")
    if isinstance(run_id, str) and run_id.strip():
        keys.append(("run_id", run_id.strip()))
    return keys


def _unique_allowed(records):
    """Return allowed records with duplicate runs kept once.

    If duplicate lines for one run have different times, keep the later time
    so a duplicate cannot move the run out of the window or shorten the wait.
    """
    chosen = []
    key_to_index = {}
    for record in records:
        if record.get("refused") is True:
            continue
        keys = _run_keys(record)
        matches = [key_to_index[key] for key in keys if key in key_to_index]
        if not matches:
            index = len(chosen)
            chosen.append(record)
            for key in keys:
                key_to_index[key] = index
            continue
        index = matches[0]
        existing = chosen[index]
        try:
            if _record_time(record) > _record_time(existing):
                chosen[index] = record
                for key in keys:
                    key_to_index[key] = index
        except (TypeError, ValueError):
            pass
    return chosen

def _weekly_dropout_message(label, limit, target, oldest):
    drop = oldest + WEEK_WINDOW
    times = product_protections.minneapolis_time(drop)
    return (
        "Refused: the free run %s weekly limit of %d runs in any 7-day window "
        "is reached for %s. The oldest run in the window drops out at %s "
        "(%s Minneapolis). Try again at or after that time."
        % (label, limit, target, times["time_utc"], times["time_minneapolis"])
    )


def _append_refusal(
    store_path,
    stream,
    moment,
    repo_id,
    repository,
    family_id,
    family_repository,
    account,
    reason_code,
):
    """Append one refusal line with a marker and a short reason code."""
    allowed_lines = [
        record for record in stream if record.get("refused") is not True
    ]
    allowed = _unique_allowed(allowed_lines)
    today = _local_date(moment)
    today_allowed = 0
    for record in allowed:
        when = _record_time(record)
        if _local_date(when) == today:
            today_allowed += 1
    prev_hash = allowed_lines[-1]["hash"] if allowed_lines else GENESIS_HASH
    record = {}
    record.update(product_protections.minneapolis_time(moment))
    record.update(
        {
            "repo_id": repo_id,
            "repository": repository,
            "family_id": family_id,
            "family_repository": family_repository,
            "account": account,
            "commit": NO_RUN_MARKER,
            "date": today,
            "result": "refused",
            "refused": True,
            "reason_code": reason_code,
            "counter": len(allowed),
            "day_count": today_allowed,
            "prev_hash": prev_hash,
        }
    )
    record["hash"] = _record_hash(record)
    folder = os.path.dirname(os.path.abspath(store_path))
    os.makedirs(folder, exist_ok=True)
    with open(store_path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def _check_limits(
    records,
    repo_id,
    repository,
    moment,
    daily_cap,
    account_daily_cap=DEFAULT_ACCOUNT_DAILY_CAP,
    family_id=None,
    family_repository=None,
    account=None,
    family_weekly_cap=DEFAULT_FAMILY_WEEKLY_CAP,
    account_weekly_cap=DEFAULT_ACCOUNT_WEEKLY_CAP,
):
    key_id = repo_id if family_id is None else family_id
    family_name = str(family_repository or repository)
    account_name = str(account or repository.split("/", 1)[0]).strip()
    timed = []
    for record in _unique_allowed(records):
        try:
            when = _record_time(record)
        except (TypeError, ValueError) as error:
            raise FreeRunRefused(
                "Refused: free run record store has a bad UTC time: %s" % error
            ) from error
        if when > moment:
            raise FreeRunRefused(
                "Refused: free run record store has a future record at %s UTC; "
                "the store cannot be trusted until that record is fixed."
                % product_protections.utc_text(when),
                reason_code="bad_record_time",
            )
        timed.append((when, record))
    last_for_family = None
    for when, record in timed:
        record_family = record.get("family_id", record.get("repo_id"))
        if record_family == key_id:
            if last_for_family is None or when > last_for_family:
                last_for_family = when
    if last_for_family is not None and moment < last_for_family + REPO_COOLDOWN:
        next_time = product_protections.utc_text(last_for_family + REPO_COOLDOWN)
        if repository.lower() == family_name.lower():
            raise FreeRunRefused(
                "Refused: %s already had a free run within the last 24 hours. "
                "One free run is allowed per repository family in 24 hours. "
                "Try again at or after %s." % (repository, next_time),
                reason_code="family_24h",
            )
        raise FreeRunRefused(
            "Refused: %s is a fork in the repository family of %s, which already "
            "had a free run within the last 24 hours. One free run is allowed per "
            "repository family in 24 hours. Try again at or after %s."
            % (repository, family_name, next_time),
            reason_code="family_24h",
        )
    today = _local_date(moment)
    today_count = 0
    account_count = 0
    for when, record in timed:
        if _local_date(when) == today:
            today_count += 1
            if account_name and _record_account(record) == account_name.lower():
                account_count += 1
    if today_count >= daily_cap:
        raise FreeRunRefused(
            "Refused: the free run daily limit of %d runs is reached for %s "
            "(Minneapolis time). Try again on the next Minneapolis day."
            % (daily_cap, today),
            reason_code="daily_cap",
        )
    if account_count >= account_daily_cap:
        raise FreeRunRefused(
            "Refused: the free run per-account daily limit of %d runs is reached "
            "for account %s on %s (Minneapolis time). One account can get at most "
            "%d free runs per Minneapolis day. Try again on the next Minneapolis day."
            % (account_daily_cap, account_name, today, account_daily_cap),
            reason_code="account_daily_cap",
        )
    family_window = [
        when
        for when, record in timed
        if when <= moment
        and when + WEEK_WINDOW > moment
        and record.get("family_id", record.get("repo_id")) == key_id
    ]
    if len(family_window) >= family_weekly_cap:
        oldest = min(family_window)
        raise FreeRunRefused(
            _weekly_dropout_message(
                "family",
                family_weekly_cap,
                "repository family %s" % family_name,
                oldest,
            ),
            reason_code="family_weekly_cap",
        )
    account_key = account_name.lower()
    account_window = [
        when
        for when, record in timed
        if when <= moment
        and when + WEEK_WINDOW > moment
        and account_key
        and _record_account(record) == account_key
    ]
    if len(account_window) >= account_weekly_cap:
        oldest = min(account_window)
        raise FreeRunRefused(
            _weekly_dropout_message(
                "per-account",
                account_weekly_cap,
                "account %s" % account_name,
                oldest,
            ),
            reason_code="account_weekly_cap",
        )
    return today, today_count


class _Reservation:
    """A held gate slot. Finish writes one append-only record line."""

    def __init__(
        self,
        store_path,
        start_index,
        today,
        today_count,
        repo_id,
        repository,
        moment,
        family_id=None,
        family_repository=None,
        account=None,
        run_id=None,
    ):
        self.store_path = store_path
        self.start_index = start_index
        self.today = today
        self.today_count = today_count
        self.repo_id = repo_id
        self.repository = repository
        self.moment = moment
        self.family_id = repo_id if family_id is None else family_id
        self.family_repository = str(family_repository or repository)
        self.account = str(account or repository.split("/", 1)[0]).strip()
        self.run_id = str(run_id).strip() if run_id is not None else ""
        self.record = None

    def finish(self, commit, result):
        """Append the finished free run record and return it."""
        if self.record is not None:
            raise FreeRunError("a free run slot can only be finished once")
        commit_text = str(commit or "").strip().lower()
        if commit_text != NO_COMMIT_MARKER and not _COMMIT_RE.fullmatch(commit_text):
            raise FreeRunError("free run record needs a full 40-character commit SHA or no-commit")
        if result not in ("pass", "fail"):
            raise FreeRunError("free run result must be 'pass' or 'fail'")
        records = _read_records(self.store_path)
        unique_count = len(_unique_allowed(records))
        prev_hash = records[-1]["hash"] if records else GENESIS_HASH
        record = {}
        record.update(product_protections.minneapolis_time(self.moment))
        record.update(
            {
                "repo_id": self.repo_id,
                "repository": self.repository,
                "family_id": self.family_id,
                "family_repository": self.family_repository,
                "account": self.account,
                "commit": commit_text,
                "date": self.today,
                "result": result,
                "counter": unique_count + 1,
                "day_count": self.today_count + 1,
                "prev_hash": prev_hash,
            }
        )
        if self.run_id:
            record["run_id"] = self.run_id
        record["hash"] = _record_hash(record)
        folder = os.path.dirname(os.path.abspath(self.store_path))
        os.makedirs(folder, exist_ok=True)
        with open(self.store_path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        self.record = record
        return record


class FreeRunError(RuntimeError):
    """The free run could not complete after its slot was opened."""


class FreeRunTimeout(RuntimeError):
    """The free run reached its wall-clock time limit."""


class FreeRunGate:
    """Checks the public-run limits and appends one record per finished run."""

    def __init__(
        self,
        store_path,
        daily_cap=DEFAULT_DAILY_CAP,
        now=None,
        account_daily_cap=DEFAULT_ACCOUNT_DAILY_CAP,
        family_weekly_cap=DEFAULT_FAMILY_WEEKLY_CAP,
        account_weekly_cap=DEFAULT_ACCOUNT_WEEKLY_CAP,
    ):
        caps = {
            "daily_cap": daily_cap,
            "account_daily_cap": account_daily_cap,
            "family_weekly_cap": family_weekly_cap,
            "account_weekly_cap": account_weekly_cap,
        }
        for name, value in caps.items():
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError("%s must be a positive integer" % name)
        self.store_path = store_path
        self.daily_cap = daily_cap
        self.account_daily_cap = account_daily_cap
        self.family_weekly_cap = family_weekly_cap
        self.account_weekly_cap = account_weekly_cap
        self.now = _now_utc(now) if now is not None else None

    @contextlib.contextmanager
    def slot(
        self,
        repo_id,
        repository,
        now=None,
        family_id=None,
        family_repository=None,
        account=None,
        run_id=None,
    ):
        """Hold an exclusive slot after the limits pass.

        The lock stays held until the slot exits, so two requests that arrive
        together cannot both pass the daily caps, the per-account cap or the
        per-family check.
        """
        if isinstance(repo_id, bool) or not isinstance(repo_id, int) or repo_id < 1:
            raise FreeRunRefused("Refused: repository id is needed for the free run gate.")
        if family_id is None:
            family_id = repo_id
        if (
            isinstance(family_id, bool)
            or not isinstance(family_id, int)
            or family_id < 1
        ):
            raise FreeRunRefused("Refused: upstream repository id is needed for the free run gate.")
        moment = _now_utc(now if now is not None else self.now)
        family_name = str(family_repository or repository)
        account_name = str(account or repository.split("/", 1)[0]).strip()
        with _store_lock(self.store_path):
            stream = _read_stream(self.store_path)
            records = [record for record in stream if not record.get("refused")]
            try:
                today, today_count = _check_limits(
                    records,
                    repo_id,
                    repository,
                    moment,
                    self.daily_cap,
                    account_daily_cap=self.account_daily_cap,
                    family_id=family_id,
                    family_repository=family_name,
                    account=account_name,
                    family_weekly_cap=self.family_weekly_cap,
                    account_weekly_cap=self.account_weekly_cap,
                )
            except FreeRunRefused as error:
                if getattr(error, "reason_code", None):
                    _append_refusal(
                        self.store_path,
                        stream,
                        moment,
                        repo_id,
                        repository,
                        family_id,
                        family_name,
                        account_name,
                        error.reason_code,
                    )
                raise
            reservation = _Reservation(
                self.store_path,
                len(records),
                today,
                today_count,
                repo_id,
                repository,
                moment,
                family_id=family_id,
                family_repository=family_name,
                account=account_name,
                run_id=run_id,
            )
            yield reservation


def _ordered_findings(findings):
    return sorted(
        findings or [],
        key=lambda item: (
            -int(item.get("weight", 0) or 0),
            str(item.get("title", "")),
            str(item.get("where", "")),
        ),
    )


def _inside_root(root, path):
    """Return True only when the real path stays inside root."""
    try:
        root_real = os.path.realpath(root)
        target_real = os.path.realpath(path)
        return os.path.commonpath([root_real, target_real]) == root_real
    except ValueError:
        return False


def _safe_child_path(root, rel):
    """Return the path for rel only when rel is safe and inside root."""
    text = str(rel or "").replace("\\", "/")
    if not text or os.path.isabs(text):
        return None
    parts = text.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return None
    root_abs = os.path.abspath(root)
    candidate = os.path.abspath(os.path.join(root_abs, *parts))
    try:
        if os.path.commonpath([root_abs, candidate]) != root_abs:
            return None
    except ValueError:
        return None
    if not _inside_root(root_abs, candidate):
        return None
    return candidate


def _safety_finding(title, where, why, first_step, hostile=False, level="high", weight=950):
    finding = customer_sandbox.make_finding(
        "free_run",
        "malicious data" if hostile else "errors",
        title,
        where,
        why,
        detail="The free run skipped this unsafe path and did not follow it.",
        weight=weight,
    )
    finding["first_step"] = first_step
    if hostile:
        finding["hostile"] = True
        finding["level"] = level
    return finding


def _build_safe_mirror(checkout, mirror, repository, limits, clock=None):
    """Copy only safe regular files into mirror and enforce the hard limits."""
    root = os.path.abspath(checkout)
    findings = []
    os.makedirs(mirror, exist_ok=True)
    file_count = 0
    total_bytes = 0
    max_depth = int(limits["max_tree_depth"])
    max_files = int(limits["max_files"])
    max_file_bytes = int(limits["max_file_bytes"])
    max_total_bytes = int(limits["max_total_bytes"])
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        if clock is not None and clock.remaining() <= 0:
            raise FreeRunTimeout("the free run wall-clock time limit was reached")
        rel_dir = os.path.relpath(dirpath, root).replace(os.sep, "/")
        depth = 0 if rel_dir == "." else len(rel_dir.split("/"))
        if depth > max_depth:
            raise FreeRunRefused(
                "Refused: %s has a folder tree deeper than the free run limit of %d levels."
                % (repository, max_depth)
            )
        keep_dirs = []
        for name in sorted(dirnames):
            if name in intelligent_defusion.SKIP_DIRS:
                continue
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            if os.path.islink(path):
                if not _inside_root(root, path):
                    findings.append(
                        _safety_finding(
                            "Symbolic link points outside the checkout",
                            rel,
                            "A link can make a check read a file outside the cloned repository.",
                            "Remove the link or point it at a file inside the repository.",
                            hostile=True,
                            level="high",
                        )
                    )
                continue
            if depth + 1 > max_depth:
                raise FreeRunRefused(
                    "Refused: %s has a folder tree deeper than the free run limit of %d levels."
                    % (repository, max_depth)
                )
            keep_dirs.append(name)
        dirnames[:] = keep_dirs
        for name in sorted(filenames):
            if clock is not None and clock.remaining() <= 0:
                raise FreeRunTimeout("the free run wall-clock time limit was reached")
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            is_workflow = rel.startswith(".github/workflows/") and name.endswith((".yml", ".yaml"))
            try:
                st = os.lstat(path)
            except OSError:
                continue
            if stat.S_ISLNK(st.st_mode):
                if not os.path.exists(path):
                    if is_workflow:
                        findings.append(
                            _safety_finding(
                                "Workflow file is a broken symbolic link",
                                rel,
                                "A broken link can stop the workflow check or hide the real file.",
                                "Replace the link with the real workflow file.",
                                hostile=False,
                                weight=800,
                            )
                        )
                    continue
                if not _inside_root(root, path):
                    findings.append(
                        _safety_finding(
                            "Symbolic link points outside the checkout",
                            rel,
                            "A link can make a check read a file outside the cloned repository.",
                            "Remove the link or point it at a file inside the repository.",
                            hostile=True,
                            level="high",
                        )
                    )
                elif is_workflow:
                    findings.append(
                        _safety_finding(
                            "Workflow file is a symbolic link",
                            rel,
                            "A symbolic link in workflows can hide the real workflow file.",
                            "Replace the link with the real workflow file.",
                            hostile=False,
                            weight=750,
                        )
                    )
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            if _safe_child_path(root, rel) is None:
                findings.append(
                    _safety_finding(
                        "Unsafe repository path was skipped",
                        rel,
                        "A path with '..' or a path outside the checkout must never be read.",
                        "Remove the unsafe path from the repository.",
                        hostile=True,
                        level="high",
                    )
                )
                continue
            file_count += 1
            if file_count > max_files:
                raise FreeRunRefused(
                    "Refused: %s has more than the free run file limit of %d files."
                    % (repository, max_files)
                )
            if st.st_size > max_file_bytes:
                raise FreeRunRefused(
                    "Refused: %s has file %s larger than the free run file size limit of %d bytes."
                    % (repository, rel, max_file_bytes)
                )
            total_bytes += st.st_size
            if total_bytes > max_total_bytes:
                raise FreeRunRefused(
                    "Refused: %s is larger than the free run total content limit of %d bytes."
                    % (repository, max_total_bytes)
                )
            dest = os.path.join(mirror, *rel.split("/"))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(path, flags)
            with os.fdopen(fd, "rb") as source, open(dest, "wb") as target:
                shutil.copyfileobj(source, target)
    return findings


def _workflow_report_findings(rows):
    findings = []
    for label, line, rule, message in rows:
        category = "third-party" if rule in ("P2", "P3") else ("gaps" if rule == "P9" else "errors")
        findings.append(
            customer_sandbox.make_finding(
                "workflow_audit",
                category,
                "Workflow issue: %s" % str(message)[:110],
                "%s:%s" % (label, line),
                "This workflow issue can fail a check or leave a gap before release.",
                "%s %s" % (rule, message),
                weight=55,
            )
        )
    return findings


def _hostile_report_finding(detection):
    return {
        "source": "defusion",
        "class": "malicious data",
        "title": "Hostile finding: %s" % detection.get("hostile_label", "hostile content"),
        "where": "%s:%d" % (detection.get("path", "unknown"), int(detection.get("line", 1) or 1)),
        "why_cost": "A hostile item can change the result or reach real services if it runs.",
        "detail": "The free run parsed the file and did not run it.",
        "first_step": "Review the problem with the repository owner before any automation runs.",
        "weight": 900,
        "hostile": True,
        "level": detection.get("level", "high"),
    }


def analyze_free_checkout(
    repo,
    commit,
    checkout,
    wall_seconds=None,
    step_seconds=None,
    date=None,
    clock=None,
    limits=None,
):
    """Parse a bounded, symlink-free copy of the checkout. Never run repo code."""
    limits = dict(DEFAULT_LIMITS, **(limits or {}))
    when = date or dt.datetime.now(dt.timezone.utc).date().isoformat()
    clock = clock or customer_sandbox.Clock(wall_seconds or limits["wall_seconds"])
    findings = []
    with tempfile.TemporaryDirectory(prefix="free-owner-safe-") as mirror_root:
        mirror = os.path.join(mirror_root, "repo")
        findings.extend(_build_safe_mirror(checkout, mirror, repo, limits, clock=clock))
        inventory = customer_sandbox.inventory_checkout(mirror)
        findings.extend(customer_sandbox.inventory_step(inventory).get("findings") or [])
        for detection in intelligent_defusion.detect_hostile(mirror):
            findings.append(_hostile_report_finding(detection))
    try:
        workflow_rows = check_workflows.check_repo(checkout, repo)
    except (check_workflows.WorkflowError, OSError) as error:
        findings.append(
            _safety_finding(
                "Workflow audit could not finish",
                "repo root",
                "An incomplete workflow audit hides later workflow faults.",
                "Fix or remove the unsafe workflow file, then run the free audit again.",
                hostile=False,
                weight=60,
            )
        )
        findings[-1]["detail"] = str(error)
    else:
        findings.extend(_workflow_report_findings(workflow_rows))
    return {
        "schema_version": 1,
        "mode": "free-owner-static",
        "repository": repo,
        "commit": commit,
        "date": when,
        "limits": {
            "wall_seconds": int(wall_seconds or limits["wall_seconds"]),
            "step_seconds": int(step_seconds or limits["step_seconds"]),
            "max_file_bytes": limits["max_file_bytes"],
            "max_total_bytes": limits["max_total_bytes"],
            "max_files": limits["max_files"],
            "max_tree_depth": limits["max_tree_depth"],
        },
        "findings": findings,
        "inventory": inventory,
    }


def render_free_report(result, moment, run_id="local"):
    """Render the full plain-word free report with every finding."""
    repository = str(result.get("repository") or "unknown")
    commit = str(result.get("commit") or "unknown")
    findings = _ordered_findings(result.get("findings"))
    times = product_protections.minneapolis_time(moment)
    lines = [
        "# Free audit report for %s" % repository,
        "",
        "Repository: https://github.com/%s" % repository,
        "Commit: %s" % commit,
        "Date: %s (Minneapolis)" % times["time_minneapolis"],
        "UTC: %s" % times["time_utc"],
        "",
        "Result: %s" % ("FAIL" if findings else "PASS"),
        "",
    ]
    note = str(result.get("note") or "").strip()
    if note:
        lines.append(note)
        lines.append("")
    if not findings:
        lines.append("No cause was found by this run.")
        lines.append("")
        lines.append(WATCH_PASS_LINE)
    else:
        lines.append("## What failed, the cause, and the smallest fix")
        lines.append("")
        for item in findings:
            if item.get("hostile"):
                level = item.get("level", "unknown")
                lines.append("### Hostile problem found at level %s" % level)
                lines.append(
                    "- What failed: A hostile item that can change the result if it runs."
                )
                lines.append("- Where it starts: %s" % item.get("where", "unknown"))
                lines.append(
                    "- Cause: Hostile content was found and contained before it could run."
                )
                lines.append(
                    "- Smallest fix: Review the problem with the repository owner before any automation runs."
                )
            else:
                lines.append("### %s" % item.get("title", "Problem"))
                lines.append("- What failed: %s" % item.get("title", "Problem"))
                lines.append("- Where it starts: %s" % item.get("where", "unknown"))
                lines.append("- Cause: %s" % item.get("why_cost", "unknown"))
                lines.append(
                    "- Smallest fix: %s"
                    % item.get("first_step", "Start at this place first and prove the smallest safe fix.")
                )
            lines.append("")
        lines.append(WATCH_FAIL_LINE)
    body = "\n".join(lines).rstrip() + "\n"
    slug = product_protections.customer_slug(repository)
    return product_protections.add_customer_watermark(body, slug, run_id, times["time_utc"])


_REPORT_FINDING_KEYS = ("title", "where", "why_cost", "first_step", "hostile", "level", "weight")


def report_payload(result):
    """Return only the plain report fields, separated from the full room result.

    The report never carries inventory, evidence or secret-shaped values. The
    JSON round trip gives the report a plain copy with no references into the
    full result object (K-189).
    """
    findings = []
    for item in result.get("findings") or []:
        if not isinstance(item, dict):
            continue
        entry = {}
        for key in _REPORT_FINDING_KEYS:
            if key not in item:
                continue
            value = item[key]
            if key == "hostile":
                entry[key] = bool(value)
            elif key == "level":
                entry[key] = str(value)[:20]
            elif key == "weight":
                try:
                    entry[key] = int(value or 0)
                except (TypeError, ValueError):
                    entry[key] = 0
            else:
                entry[key] = str(value)[:2000]
        findings.append(entry)
    payload = {
        "repository": str(result.get("repository") or "unknown"),
        "commit": str(result.get("commit") or "unknown"),
        "note": str(result.get("note") or "")[:500],
        "findings": findings,
    }
    return json.loads(json.dumps(payload, ensure_ascii=False))


def write_free_report(result, out_dir, moment, run_id="local"):
    """Write the full free report to free-report.md and return its path."""
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, REPORT_FILENAME)
    text = render_free_report(report_payload(result), moment, run_id=run_id)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return path


def _add_run_notes(result, meta, family):
    """Append the fork and archived notes without hiding earlier notes."""
    notes = [str(result.get("note") or "").strip()]
    if family.get("is_fork"):
        notes.append(
            "This repository is a fork. This run counted against the upstream repository %s."
            % family.get("repository")
        )
    if meta.get("archived"):
        notes.append(
            "This repository is archived. The run checked the default branch head as it is."
        )
    result["note"] = "\n".join(note for note in notes if note)


def _timeout_result(full_name, commit, date, wall_limit):
    finding = customer_sandbox.make_finding(
        "free_run",
        "errors",
        "Run stopped at the time limit",
        "repository checkout",
        "The repository took longer than the free run time limit of %d seconds." % wall_limit,
        "The free run stopped waiting and wrote this honest result instead of hanging.",
        weight=1000,
    )
    finding["first_step"] = "Try a smaller repository, or wait for a smaller default branch."
    return {
        "schema_version": 1,
        "mode": "free-owner-timeout",
        "repository": full_name,
        "commit": commit,
        "date": date,
        "limits": {"wall_seconds": int(wall_limit)},
        "findings": [finding],
    }


def run_free_audit(
    repo,
    store_path=DEFAULT_STORE_PATH,
    out_dir=DEFAULT_OUT_DIR,
    config_path=None,
    wall_seconds=None,
    step_seconds=None,
    now=None,
    run_id=None,
    metadata_lookup=None,
    head_lookup=None,
    clone_func=None,
    analyze_func=None,
):
    """Gate, clone, parse safely, write the full report, and append one record."""
    owner, name = parse_repository(repo)
    full_name = "%s/%s" % (owner, name)
    config = load_config(config_path)
    wall_limit = config["wall_seconds"] if wall_seconds is None else wall_seconds
    step_limit = config["step_seconds"] if step_seconds is None else step_seconds
    if (
        isinstance(wall_limit, bool)
        or not isinstance(wall_limit, int)
        or wall_limit < 1
        or isinstance(step_limit, bool)
        or not isinstance(step_limit, int)
        or step_limit < 1
    ):
        raise FreeRunRefused("Refused: wall and step limits must be positive integers.")
    meta = check_public_repository(full_name, metadata_lookup=metadata_lookup)
    size_kb = meta.get("size") or 0
    if size_kb > config["max_repo_kb"]:
        raise FreeRunRefused(
            "Refused: %s is larger than the free run repository size limit of %d KB."
            % (full_name, config["max_repo_kb"])
        )
    family = resolve_repository_family(
        full_name, meta, metadata_lookup=metadata_lookup
    )
    branch = meta["default_branch"]
    lookup_head = head_lookup or fetch_default_branch_head
    moment = _now_utc(now)
    run_id = str(run_id or os.environ.get("GITHUB_RUN_ID") or "local")
    date = _local_date(moment)
    gate = FreeRunGate(
        store_path,
        daily_cap=config["daily_cap"],
        account_daily_cap=config["account_daily_cap"],
        family_weekly_cap=config["family_weekly_cap"],
        account_weekly_cap=config["account_weekly_cap"],
        now=moment,
    )
    slot_args = {
        "now": moment,
        "family_id": family["id"],
        "family_repository": family["repository"],
        "account": owner,
    }
    try:
        if not branch:
            raise FreeRunEmptyRepository("%s has no default branch commit" % full_name)
        commit = lookup_head(full_name, branch)
    except FreeRunEmptyRepository:
        if size_kb > 0:
            raise FreeRunRefused(
                "Refused: could not read the default branch head for %s." % full_name
            )
        with gate.slot(meta["id"], full_name, **slot_args) as slot:
            result = {
                "schema_version": 1,
                "mode": "free-owner-empty",
                "repository": full_name,
                "commit": "none",
                "date": date,
                "note": "This repository has no commits on its default branch. There is nothing to check.",
                "findings": [],
            }
            _add_run_notes(result, meta, family)
            report_result = report_payload(result)
            report_path = write_free_report(report_result, out_dir, moment, run_id=run_id)
            record = slot.finish(NO_COMMIT_MARKER, "pass")
        return result, report_path, record
    commit = str(commit or "").strip().lower()
    if not _COMMIT_RE.fullmatch(commit):
        raise FreeRunRefused(
            "Refused: the default branch head for %s is not a full commit SHA."
            % full_name
        )
    clone = clone_func or customer_sandbox.clone_pinned
    analyze = analyze_func or analyze_free_checkout
    with gate.slot(meta["id"], full_name, **slot_args) as slot:
        clock = customer_sandbox.Clock(wall_limit)
        box = {}

        def work():
            try:
                with tempfile.TemporaryDirectory(prefix="free-owner-run-") as room:
                    checkout = clone(full_name, commit, room, clock, step_limit)
                    box["result"] = analyze(
                        full_name,
                        commit,
                        checkout,
                        wall_seconds=wall_limit,
                        step_seconds=step_limit,
                        date=date,
                        clock=clock,
                        limits=config,
                    )
            except BaseException as error:  # noqa: BLE001 - re-raised below
                box["error"] = error

        worker = threading.Thread(target=work, daemon=True)
        worker.start()
        worker.join(wall_limit)
        if worker.is_alive():
            result = _timeout_result(full_name, commit, date, wall_limit)
        else:
            if "error" in box:
                if isinstance(box["error"], FreeRunTimeout):
                    result = _timeout_result(full_name, commit, date, wall_limit)
                else:
                    raise box["error"]
            else:
                result = box.get("result")
        if not isinstance(result, dict):
            raise FreeRunError("the analysis did not return a result object")
        _add_run_notes(result, meta, family)
        report_result = report_payload(result)
        report_path = write_free_report(report_result, out_dir, moment, run_id=run_id)
        outcome = "fail" if report_result.get("findings") else "pass"
        record = slot.finish(commit, outcome)
    return result, report_path, record


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Run one free public audit on a repository's default branch head."
    )
    parser.add_argument("--repository", required=True, help="public repository as owner/repo")
    parser.add_argument(
        "--store",
        default=DEFAULT_STORE_PATH,
        help="append-only free run record store (default: free-runs/audit.jsonl)",
    )
    parser.add_argument(
        "--out-dir",
        default=DEFAULT_OUT_DIR,
        help="folder for the free report (default: free-report)",
    )
    parser.add_argument(
        "--config",
        default=None,
        help="free run settings JSON (default: config/free-owner-run.json)",
    )
    parser.add_argument(
        "--wall-seconds",
        type=int,
        default=None,
        help="wall-clock limit for the run (default: config/free-owner-run.json)",
    )
    parser.add_argument(
        "--step-seconds",
        type=int,
        default=None,
        help="limit for each step (default: config/free-owner-run.json)",
    )
    args = parser.parse_args(argv)
    if (args.wall_seconds is not None and args.wall_seconds < 1) or (
        args.step_seconds is not None and args.step_seconds < 1
    ):
        print("free owner run: wall and step limits must be positive", file=sys.stderr)
        return 2
    try:
        result, report_path, record = run_free_audit(
            args.repository,
            store_path=args.store,
            out_dir=args.out_dir,
            config_path=args.config,
            wall_seconds=args.wall_seconds,
            step_seconds=args.step_seconds,
        )
    except FreeRunRefused as error:
        print(str(error), file=sys.stderr)
        return 2
    except (FreeRunError, customer_sandbox.SandboxError, FreeRunTimeout) as error:
        print("free owner run failed: %s" % error, file=sys.stderr)
        return 1
    print(
        "Free run complete for %s at %s: %s (counter %d)."
        % (record["repository"], record["commit"], record["result"].upper(), record["counter"])
    )
    print("Free report: %s" % report_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
