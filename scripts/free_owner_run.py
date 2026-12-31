#!/usr/bin/env python3
"""Run one free public audit for a repository owner.

The free run is the real room result, not a teaser. It runs the same checks
as the paid sandbox room on the current default branch head of one public
repository and prints every finding with what failed, the cause in plain words
and the smallest fix. It never cuts the list down.

The gate keeps the free path honest:

- public repositories only;
- one free run per repository in 24 hours, keyed by the numeric repository id;
- one total cap per Minneapolis day so a burst cannot burn the runner;
- a clear `Refused:` message on any limit; a refusal is never a pass.

Each completed free run appends one hash-chained JSON line to the record store.
The line holds the repository, repository id, commit, Minneapolis date, result,
counter and the exact UTC time. The store never holds repository code.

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
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request

import customer_sandbox
import product_protections

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_CONFIG_PATH = os.path.join(ROOT, "config", "free-owner-run.json")
DEFAULT_STORE_PATH = os.path.join(ROOT, "free-runs", "audit.jsonl")
DEFAULT_OUT_DIR = "free-report"
DEFAULT_DAILY_CAP = 10
REPO_COOLDOWN = dt.timedelta(hours=24)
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
_RUN_LOCKS = {}
_RUN_LOCKS_GUARD = threading.Lock()


class FreeRunRefused(RuntimeError):
    """The free run was refused by the gate. A refusal is never a pass."""


class FreeRunStoreError(ValueError):
    """The append-only free run record store is missing a valid chain."""


def load_config(path=None):
    """Read the free run settings and return the daily total cap."""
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
    cap = payload.get("daily_cap")
    if isinstance(cap, bool) or not isinstance(cap, int) or cap < 1:
        raise FreeRunRefused("Refused: free run daily_cap must be a positive integer.")
    return {"daily_cap": cap}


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
    return {
        "full_name": str(payload.get("full_name") or full_name),
        "id": repo_id,
        "private": bool(payload.get("private")),
        "default_branch": str(payload.get("default_branch") or "").strip() or None,
    }


def check_public_repository(repo, metadata_lookup=None):
    """Refuse a private or unconfirmed repository with the public-only reason."""
    owner, name = parse_repository(repo)
    full_name = "%s/%s" % (owner, name)
    lookup = metadata_lookup or fetch_repository_metadata
    meta = lookup(full_name)
    if not isinstance(meta, dict) or meta.get("private") or not meta.get("id"):
        raise FreeRunRefused(PUBLIC_ONLY_MESSAGE % full_name)
    if not meta.get("default_branch"):
        raise FreeRunRefused(
            "Refused: could not confirm the default branch for %s." % full_name
        )
    return meta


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


def verify_free_run_store(path):
    """Verify every line and hash link in the append-only record store."""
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
        if record.get("prev_hash") != expected_prev:
            raise FreeRunStoreError(
                "record store line %d does not link to the line before it" % number
            )
        actual = str(record.get("hash") or "")
        if actual != _record_hash(record):
            raise FreeRunStoreError(
                "record store line %d hash does not match its content" % number
            )
        expected_prev = actual
        records.append(record)
    return records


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
    return dt.datetime.fromisoformat(text).astimezone(dt.timezone.utc)


def _check_limits(records, repo_id, repository, moment, daily_cap):
    last_for_repo = None
    for record in records:
        if record.get("repo_id") == repo_id:
            try:
                when = _record_time(record)
            except ValueError as error:
                raise FreeRunRefused(
                    "Refused: free run record store has a bad UTC time: %s" % error
                ) from error
            if last_for_repo is None or when > last_for_repo:
                last_for_repo = when
    if last_for_repo is not None and moment < last_for_repo + REPO_COOLDOWN:
        next_time = product_protections.utc_text(last_for_repo + REPO_COOLDOWN)
        raise FreeRunRefused(
            "Refused: %s already had a free run within the last 24 hours. "
            "One free run is allowed per repository in 24 hours. "
            "Try again at or after %s." % (repository, next_time)
        )
    today = _local_date(moment)
    today_count = 0
    for record in records:
        try:
            when = _record_time(record)
        except ValueError as error:
            raise FreeRunRefused(
                "Refused: free run record store has a bad UTC time: %s" % error
            ) from error
        if _local_date(when) == today:
            today_count += 1
    if today_count >= daily_cap:
        raise FreeRunRefused(
            "Refused: the free run daily limit of %d runs is reached for %s "
            "(Minneapolis time). Try again on the next Minneapolis day."
            % (daily_cap, today)
        )
    return today, today_count


class _Reservation:
    """A held gate slot. Finish writes one append-only record line."""

    def __init__(self, store_path, start_index, today, today_count, repo_id, repository, moment):
        self.store_path = store_path
        self.start_index = start_index
        self.today = today
        self.today_count = today_count
        self.repo_id = repo_id
        self.repository = repository
        self.moment = moment
        self.record = None

    def finish(self, commit, result):
        """Append the finished free run record and return it."""
        if self.record is not None:
            raise FreeRunError("a free run slot can only be finished once")
        commit_text = str(commit or "").strip().lower()
        if not _COMMIT_RE.fullmatch(commit_text):
            raise FreeRunError("free run record needs a full 40-character commit SHA")
        if result not in ("pass", "fail"):
            raise FreeRunError("free run result must be 'pass' or 'fail'")
        records = _read_records(self.store_path)
        prev_hash = records[-1]["hash"] if records else GENESIS_HASH
        record = {}
        record.update(product_protections.minneapolis_time(self.moment))
        record.update(
            {
                "repo_id": self.repo_id,
                "repository": self.repository,
                "commit": commit_text,
                "date": self.today,
                "result": result,
                "counter": len(records) + 1,
                "day_count": self.today_count + 1,
                "prev_hash": prev_hash,
            }
        )
        record["hash"] = _record_hash(record)
        folder = os.path.dirname(os.path.abspath(self.store_path))
        os.makedirs(folder, exist_ok=True)
        with open(self.store_path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        self.record = record
        return record


class FreeRunError(RuntimeError):
    """The free run could not complete after its slot was opened."""


class FreeRunGate:
    """Checks the public-run limits and appends one record per finished run."""

    def __init__(self, store_path, daily_cap=DEFAULT_DAILY_CAP, now=None):
        if isinstance(daily_cap, bool) or not isinstance(daily_cap, int) or daily_cap < 1:
            raise ValueError("daily_cap must be a positive integer")
        self.store_path = store_path
        self.daily_cap = daily_cap
        self.now = _now_utc(now) if now is not None else None

    @contextlib.contextmanager
    def slot(self, repo_id, repository, now=None):
        """Hold an exclusive slot after the limits pass.

        The lock stays held until the slot exits, so two requests that arrive
        together cannot both pass the daily cap or the per-repo check.
        """
        if isinstance(repo_id, bool) or not isinstance(repo_id, int) or repo_id < 1:
            raise FreeRunRefused("Refused: repository id is needed for the free run gate.")
        moment = _now_utc(now if now is not None else self.now)
        with _store_lock(self.store_path):
            records = _read_records(self.store_path)
            today, today_count = _check_limits(
                records, repo_id, repository, moment, self.daily_cap
            )
            reservation = _Reservation(
                self.store_path,
                len(records),
                today,
                today_count,
                repo_id,
                repository,
                moment,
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


def run_free_audit(
    repo,
    store_path=DEFAULT_STORE_PATH,
    out_dir=DEFAULT_OUT_DIR,
    config_path=None,
    wall_seconds=customer_sandbox.DEFAULT_WALL_SECONDS,
    step_seconds=customer_sandbox.DEFAULT_STEP_SECONDS,
    now=None,
    run_id=None,
    metadata_lookup=None,
    head_lookup=None,
    clone_func=None,
    analyze_func=None,
):
    """Gate, clone, analyze, write the full report, and append one record."""
    owner, name = parse_repository(repo)
    full_name = "%s/%s" % (owner, name)
    config = load_config(config_path)
    meta = check_public_repository(full_name, metadata_lookup=metadata_lookup)
    branch = meta["default_branch"]
    lookup_head = head_lookup or fetch_default_branch_head
    commit = lookup_head(full_name, branch)
    commit = str(commit or "").strip().lower()
    if not _COMMIT_RE.fullmatch(commit):
        raise FreeRunRefused(
            "Refused: the default branch head for %s is not a full commit SHA."
            % full_name
        )
    moment = _now_utc(now)
    run_id = str(run_id or os.environ.get("GITHUB_RUN_ID") or "local")
    clone = clone_func or customer_sandbox.clone_pinned
    analyze = analyze_func or customer_sandbox.analyze_checkout
    gate = FreeRunGate(store_path, daily_cap=config["daily_cap"], now=moment)
    with gate.slot(meta["id"], full_name, now=moment) as slot:
        clock = customer_sandbox.Clock(wall_seconds)
        with tempfile.TemporaryDirectory(prefix="free-owner-run-") as room:
            checkout = clone(full_name, commit, room, clock, step_seconds)
            result = analyze(
                full_name,
                commit,
                checkout,
                wall_seconds=wall_seconds,
                step_seconds=step_seconds,
                date=_local_date(moment),
                clock=clock,
            )
            if not isinstance(result, dict):
                raise FreeRunError("the analysis did not return a result object")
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
        default=customer_sandbox.DEFAULT_WALL_SECONDS,
        help="wall-clock limit for the run",
    )
    parser.add_argument(
        "--step-seconds",
        type=int,
        default=customer_sandbox.DEFAULT_STEP_SECONDS,
        help="limit for each step",
    )
    args = parser.parse_args(argv)
    if args.wall_seconds < 1 or args.step_seconds < 1:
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
    except (FreeRunError, customer_sandbox.SandboxError) as error:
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
