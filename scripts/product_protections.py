#!/usr/bin/env python3
"""Product protections for the customer sandbox room.

Four small protections live here:

- report watermarks for customer.md and private.json, with a short body hash
  and a customer-only notice that does not reveal any room method;
- an append-only audit trail in JSON lines, timestamped in Minneapolis time
  with the exact UTC time behind it, with a hash chain so a changed line is
  noticed;
- the private trade secret register reader and scanner;
- a helper that turns findings into counts by level only for the audit trail.

Plain Python 3. No third-party packages are imported here.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
from zoneinfo import ZoneInfo

LICENCE_OWNER = "Jermont Arthur Powell"
MINNEAPOLIS_TZ = ZoneInfo("America/Chicago")
GENESIS_HASH = "0" * 64
AUDIT_FILENAME = "audit.jsonl"
TRADE_SECRET_PATH = os.path.join("config", "trade-secrets.json")
WATERMARK_NOTICE = "Issued to %s only."
_BODY_HASH_LENGTH = 16

CUSTOMER_MARKER_RE = re.compile(
    r"(?P<body>.*)\n---\n"
    r"Customer: (?P<slug>[^|\n]+) \| Run: (?P<run_id>[^|\n]+) \| "
    r"UTC: (?P<utc>[^|\n]+) \| Body-SHA256: (?P<sha>[0-9a-f]{8,64})\n"
    r"Issued to (?P<issued>[^\n]+) only\.\n\Z",
    re.S,
)
_UTC_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z")


class WatermarkError(ValueError):
    """Raised when a report watermark is missing, malformed or mismatched."""


class AuditTrailError(ValueError):
    """Raised when an audit trail line is missing, broken or rewritten."""


def customer_slug(repository):
    """Return the customer slug for one owner/repo pair."""
    return str(repository or "unknown").replace("/", "-").replace("\\", "-")


def as_utc(value=None):
    """Return an aware UTC datetime from None, a datetime or an ISO string."""
    if value is None:
        moment = dt.datetime.now(dt.timezone.utc)
    elif isinstance(value, dt.datetime):
        moment = value
    else:
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            moment = dt.datetime.fromisoformat(text)
        except ValueError as error:
            raise ValueError("bad UTC time: %s" % value) from error
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.timezone.utc)
    return moment.astimezone(dt.timezone.utc)


def utc_text(value=None):
    """Return exact UTC text with a trailing Z and no fractions."""
    return as_utc(value).strftime("%Y-%m-%dT%H:%M:%SZ")


def minneapolis_time(value=None):
    """Return Minneapolis local time first and exact UTC behind it."""
    moment = as_utc(value)
    local = moment.astimezone(MINNEAPOLIS_TZ)
    return {
        "time_minneapolis": local.strftime("%Y-%m-%d %H:%M:%S %Z"),
        "time_utc": moment.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def short_hash(body, length=_BODY_HASH_LENGTH):
    """Return a short SHA-256 hex digest of a report body."""
    raw = body.encode("utf-8") if isinstance(body, str) else bytes(body)
    return hashlib.sha256(raw).hexdigest()[: int(length)]


def _watermark_fields(slug, run_id, utc_time, body):
    slug = str(slug).strip()
    run_id = str(run_id).strip()
    when = utc_text(utc_time)
    if not slug or not run_id:
        raise WatermarkError("watermark needs a customer slug and a run id")
    return {
        "customer_slug": slug,
        "run_id": run_id,
        "created_utc": when,
        "body_sha256": short_hash(body),
        "issued_to": slug,
        "notice": WATERMARK_NOTICE % slug,
    }


def _canonical_private_body(report):
    body = {key: value for key, value in report.items() if key != "watermark"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def add_private_watermark(report, slug, run_id, utc_time=None):
    """Return a copy of the private report with a small watermark field."""
    if not isinstance(report, dict):
        raise WatermarkError("private report must be a JSON object")
    clean = {key: value for key, value in report.items() if key != "watermark"}
    marker = _watermark_fields(slug, run_id, utc_time, _canonical_private_body(clean))
    clean["watermark"] = marker
    return clean


def verify_private_watermark(report):
    """Return the private watermark or raise WatermarkError on mismatch."""
    if not isinstance(report, dict):
        raise WatermarkError("private report must be a JSON object")
    marker = report.get("watermark")
    if not isinstance(marker, dict):
        raise WatermarkError("private report has no watermark")
    required = ("customer_slug", "run_id", "created_utc", "body_sha256", "issued_to", "notice")
    missing = [key for key in required if not str(marker.get(key, "")).strip()]
    if missing:
        raise WatermarkError("private watermark is missing fields: %s" % ", ".join(missing))
    slug = str(marker["customer_slug"])
    if marker["issued_to"] != slug:
        raise WatermarkError("private watermark says it is issued to a different customer")
    if marker["notice"] != WATERMARK_NOTICE % slug:
        raise WatermarkError("private watermark customer-only notice is wrong")
    if not _UTC_RE.match(str(marker["created_utc"])):
        raise WatermarkError("private watermark UTC time is not exact UTC")
    expected = short_hash(_canonical_private_body(report))
    if marker["body_sha256"] != expected:
        raise WatermarkError("private report body does not match its watermark hash")
    return marker


def add_customer_watermark(body, slug, run_id, utc_time=None):
    """Append the small watermark block and customer-only line to report text."""
    text = str(body).rstrip() + "\n"
    marker = _watermark_fields(slug, run_id, utc_time, text)
    block = (
        "---\n"
        "Customer: %s | Run: %s | UTC: %s | Body-SHA256: %s\n"
        "Issued to %s only.\n"
        % (
            marker["customer_slug"],
            marker["run_id"],
            marker["created_utc"],
            marker["body_sha256"],
            marker["issued_to"],
        )
    )
    return text + "\n" + block


def verify_customer_watermark(text):
    """Return the customer watermark or raise WatermarkError on mismatch."""
    match = CUSTOMER_MARKER_RE.fullmatch(str(text))
    if not match:
        raise WatermarkError("customer report has no valid watermark block")
    body = match.group("body")
    slug = match.group("slug").strip()
    run_id = match.group("run_id").strip()
    when = match.group("utc").strip()
    if not slug or not run_id:
        raise WatermarkError("customer watermark needs a customer slug and a run id")
    if not _UTC_RE.match(when):
        raise WatermarkError("customer watermark UTC time is not exact UTC")
    if match.group("issued") != slug:
        raise WatermarkError("customer watermark says it is issued to a different customer")
    expected = short_hash(body)
    if match.group("sha") != expected:
        raise WatermarkError("customer report body does not match its watermark hash")
    return {
        "customer_slug": slug,
        "run_id": run_id,
        "created_utc": when,
        "body_sha256": match.group("sha"),
        "issued_to": slug,
        "notice": WATERMARK_NOTICE % slug,
    }


def _event_hash(record):
    body = {key: value for key, value in record.items() if key != "hash"}
    payload = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


_AUDIT_REQUIRED = (
    "time_minneapolis",
    "time_utc",
    "event",
    "actor",
    "repository",
    "commit",
    "room",
    "findings_by_level",
    "sent",
    "audit_file",
)


def verify_audit_trail(path):
    """Verify every line and hash link in the append-only audit trail."""
    if not os.path.isfile(path):
        raise AuditTrailError("audit trail is missing: %s" % path)
    expected_prev = GENESIS_HASH
    count = 0
    try:
        with open(path, encoding="utf-8") as handle:
            lines = handle.readlines()
    except OSError as error:
        raise AuditTrailError("audit trail cannot be read: %s" % error) from error
    for number, line in enumerate(lines, 1):
        if not line.strip():
            raise AuditTrailError("audit trail line %d is empty" % number)
        try:
            record = json.loads(line)
        except ValueError as error:
            raise AuditTrailError("audit trail line %d is not valid JSON" % number) from error
        if not isinstance(record, dict):
            raise AuditTrailError("audit trail line %d is not a JSON object" % number)
        for key in _AUDIT_REQUIRED:
            if key not in record:
                raise AuditTrailError("audit trail line %d is missing %s" % (number, key))
        if record.get("prev_hash") != expected_prev:
            raise AuditTrailError("audit trail line %d does not link to the line before it" % number)
        actual = str(record.get("hash") or "")
        expected = _event_hash(record)
        if actual != expected:
            raise AuditTrailError("audit trail line %d hash does not match its content" % number)
        expected_prev = actual
        count += 1
    return count


def append_audit_event(path, event, moment=None):
    """Append one hash-chained JSON line to an audit trail.

    An existing trail is verified before the append, so a rewritten line stops
    the run loud instead of being quietly added to.
    """
    if not isinstance(event, dict):
        raise AuditTrailError("audit event must be a JSON object")
    for key in _AUDIT_REQUIRED:
        if key not in ("time_minneapolis", "time_utc") and key not in event:
            raise AuditTrailError("audit event is missing %s" % key)
    prev_hash = GENESIS_HASH
    if os.path.exists(path) and os.path.getsize(path) > 0:
        verify_audit_trail(path)
        with open(path, encoding="utf-8") as handle:
            last = handle.readlines()[-1]
        prev_hash = json.loads(last)["hash"]
    record = {}
    record.update(minneapolis_time(moment))
    for key in _AUDIT_REQUIRED:
        if key in ("time_minneapolis", "time_utc"):
            continue
        record[key] = event[key]
    record["prev_hash"] = prev_hash
    record["hash"] = _event_hash(record)
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def sent_record(name, path):
    """Return the path name, byte count and SHA-256 for one sent report."""
    with open(path, "rb") as handle:
        raw = handle.read()
    return {
        "path": str(name),
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
    }


def finding_level(finding):
    """Return high, medium or low for one finding without exposing details."""
    level = str(finding.get("level") or "").strip().lower()
    if level in ("high", "medium", "low"):
        return level
    try:
        weight = int(finding.get("weight", 0) or 0)
    except (TypeError, ValueError):
        weight = 0
    if weight >= 80:
        return "high"
    if weight >= 40:
        return "medium"
    return "low"


def levels_from_findings(findings):
    """Return audit counts by level only, never titles, paths or recipes."""
    counts = {"high": 0, "medium": 0, "low": 0}
    for finding in findings or []:
        if isinstance(finding, dict):
            counts[finding_level(finding)] += 1
    return counts


def load_trade_secrets(root=None):
    """Read the private trade secret register and return its entries."""
    path = os.path.join(root or os.path.dirname(os.path.dirname(os.path.abspath(__file__))), TRADE_SECRET_PATH)
    try:
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, ValueError) as error:
        raise ValueError("trade secret register cannot be read: %s" % error) from error
    entries = payload.get("entries")
    if not isinstance(entries, list) or not entries:
        raise ValueError("trade secret register has no entries")
    return entries


def trade_secret_terms(entries=None):
    """Return the ordered unique registered strings."""
    terms = []
    seen = set()
    for entry in load_trade_secrets() if entries is None else entries:
        for term in entry.get("terms") or []:
            text = str(term)
            if text and text not in seen:
                seen.add(text)
                terms.append(text)
    return terms


def find_trade_secret_leaks(text, terms=None):
    """Return each registered string found in text; empty means clean."""
    if terms is None:
        terms = trade_secret_terms()
    return [term for term in terms if term in str(text)]
