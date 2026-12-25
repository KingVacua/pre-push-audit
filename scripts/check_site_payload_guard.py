#!/usr/bin/env python3
"""Keep the pinned site payload fixture and live drift check in place (P71, K-67).

K-67 was a red `site-payload-drift` run: the public `KingVacua/vacua-site`
`app/intake.py` file changed, but the pinned fixture and the manifest pin
still named the old site commit. The live check found the stale fixture. The
fix refreshed `tests/fixtures/site_payload/app_intake.py` and the manifest pin
in `config/site_payload.json` together.

Rule P71 guards that path in a checkout that carries `contract/contract.json`:

1. `config/site_payload.json` must exist and list at least one contract with
   valid paths and 40-character lowercase hex site commit and blob pins.
2. Each pinned fixture must exist, not be empty, keep its two header lines in
   step with the manifest pin, and have a body whose git blob SHA matches the
   manifest `site_blob_sha`.
3. `scripts/check_site_payload.py` must exist, not be empty, and keep the
   manifest loader, fixture validator, live contract check, `--live` flag and
   the infrastructure failure path for a fetch error (K-112).
4. `tests/test_site_payload.py` must exist, not be empty, and keep the key
   stale-fixture, live failure and fetch-infrastructure break tests.
5. `.github/workflows/site-payload-drift.yml` must parse, keep its `push` and
   `schedule` triggers, and run `scripts/check_site_payload.py --live`.

Other checkouts without the canonical contract are skipped. Malformed workflow
YAML is left to P43.

Usage:
    python3 scripts/check_site_payload_guard.py <repo-root> [--repo-name owner/name]

Output: one line per finding, `repo/file:line: P71 what is wrong and how to fix
it (K-67).`, then a count. Exit 1 when there are findings or the check itself
fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys

import workflow_text as check_workflows

RULE = "P71"
CAUSE = "K-67"
CONTRACT_REL = "contract/contract.json"
SCRIPT_REL = "scripts/check_site_payload.py"
MANIFEST_REL = "config/site_payload.json"
WORKFLOW_REL = ".github/workflows/site-payload-drift.yml"
TESTS_REL = "tests/test_site_payload.py"
MAX_TEXT_BYTES = 2 * 1024 * 1024
HEX40 = re.compile(r"^[0-9a-f]{40}$")

REQUIRED_CONTRACT_KEYS = (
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
)
REQUIRED_SCRIPT_MARKERS = (
    "--live",
    "site_payload.json",
    "def load_manifest(",
    "def validate_fixture(",
    "def _check_live_contract(",
    "def main(",
    "Site payload infrastructure failure",
    "raise FetchError(",
)
REQUIRED_TEST_CLASSES = ("SitePayloadTest",)
REQUIRED_TESTS = (
    "test_fixture_changed_without_manifest_update_fails",
    "test_fixture_header_commit_must_match_manifest",
    "test_live_mode_fails_on_stale_fixture_and_payload_drift",
    "test_live_mode_fetch_error_fails_closed",
    "test_live_fetch_error_reports_infrastructure_failure_not_drift",
    "test_manifest_rejects_unknown_keys_and_bad_pin",
    "test_live_workflow_runs_the_scheduled_live_check",
)


def label_of(rel, repo_name):
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def finding_tuple(rel, line, message, repo_name):
    text = str(message).rstrip()
    if text.endswith("."):
        text = text[:-1]
    return (label_of(rel, repo_name), int(line), RULE, "%s (%s)." % (text, CAUSE))


def failed(error):
    return (
        "checker:1: %s the check itself failed (%s: %s). A run that fails is not a "
        "clean run. Read the log and fix scripts/check_site_payload_guard.py (%s)."
        % (RULE, type(error).__name__, check_workflows.short_text(error, 200), CAUSE)
    )


def _inside(root, path):
    try:
        root_real = os.path.realpath(root)
        return os.path.commonpath([root_real, os.path.realpath(path)]) == root_real
    except ValueError:
        return False


def applies(root):
    """True for a checkout that carries the canonical contract."""
    contract = os.path.join(root, CONTRACT_REL)
    return os.path.isfile(contract) and _inside(root, contract)


def _line_with(text, needle):
    for number, line in enumerate(str(text or "").splitlines(), 1):
        if needle in line:
            return number
    return 0


def _safe_rel(value):
    if not isinstance(value, str) or not value.strip():
        return False
    if value.startswith("/") or value.startswith("\\"):
        return False
    parts = value.replace("\\", "/").split("/")
    return ".." not in parts and "." not in parts and bool(value.strip("/"))


def _git_blob_sha(data):
    header = b"blob %d\0" % len(data)
    return hashlib.sha1(header + data).hexdigest()


def _read_bytes(root, rel, repo_name, limit=MAX_TEXT_BYTES):
    path = os.path.join(root, *rel.split("/"))
    if not os.path.isfile(path) or not _inside(root, path):
        return None, None, "file is missing"
    try:
        size = os.path.getsize(path)
        if size == 0:
            return None, None, "file is empty"
        if size > limit:
            return None, None, "file is larger than the %d-byte limit" % limit
        with open(path, "rb") as handle:
            return path, handle.read(), None
    except OSError as error:
        return (
            path,
            None,
            "file cannot be read: %s" % check_workflows.short_text(error, 120),
        )


def _fixture_findings(root, entry, manifest_text, index, repo_name):
    rel = entry.get("fixture")
    if not _safe_rel(rel):
        return [
            finding_tuple(
                MANIFEST_REL,
                _line_with(manifest_text, '"fixture"') or 1,
                "contract %d fixture must be a relative path inside the repository; fix "
                "config/site_payload.json" % index,
                repo_name,
            )
        ]
    _, data, problem = _read_bytes(root, rel, repo_name)
    if problem:
        return [
            finding_tuple(
                rel,
                1,
                "pinned site payload fixture %s; refresh tests/fixtures/site_payload and "
                "the manifest pin together" % problem,
                repo_name,
            )
        ]
    lines = data.splitlines(keepends=True)
    if len(lines) < 3:
        return [
            finding_tuple(
                rel,
                1,
                "pinned site payload fixture has no two-line header and body; refresh it "
                "and the manifest pin together",
                repo_name,
            )
        ]
    try:
        first = lines[0].decode("utf-8").rstrip("\r\n")
        second = lines[1].decode("utf-8").rstrip("\r\n")
    except UnicodeDecodeError:
        return [
            finding_tuple(
                rel,
                1,
                "pinned site payload fixture header is not UTF-8; refresh it and the "
                "manifest pin together",
                repo_name,
            )
        ]
    findings = []
    expected_first = "# Pinned copy of %s %s at site commit %s." % (
        entry["site_repo"],
        entry["site_path"],
        entry["site_commit"],
    )
    expected_second = "# Source blob sha: %s." % entry["site_blob_sha"]
    if first != expected_first:
        findings.append(
            finding_tuple(
                rel,
                1,
                "pinned site payload fixture header does not match the manifest site repo, "
                "path or commit pin; refresh the fixture and manifest together",
                repo_name,
            )
        )
    if not second.startswith(expected_second):
        findings.append(
            finding_tuple(
                rel,
                2,
                "pinned site payload fixture header does not match the manifest blob pin; "
                "refresh the fixture and manifest together",
                repo_name,
            )
        )
    body = b"".join(lines[2:])
    body_blob = _git_blob_sha(body)
    if body_blob != entry["site_blob_sha"]:
        findings.append(
            finding_tuple(
                rel,
                3,
                "pinned site payload fixture body has git blob sha %s, but the manifest "
                "records %s; refresh the fixture and manifest together"
                % (body_blob, entry["site_blob_sha"]),
                repo_name,
            )
        )
    return findings


def _manifest_findings(root, repo_name):
    _, data, problem = _read_bytes(root, MANIFEST_REL, repo_name)
    if problem:
        return [
            finding_tuple(
                MANIFEST_REL,
                1,
                "site payload manifest %s; restore config/site_payload.json with its "
                "contract and pin" % problem,
                repo_name,
            )
        ]
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return [
            finding_tuple(
                MANIFEST_REL,
                1,
                "site payload manifest is not UTF-8; restore a valid JSON manifest",
                repo_name,
            )
        ]
    try:
        doc = json.loads(text)
    except json.JSONDecodeError as error:
        return [
            finding_tuple(
                MANIFEST_REL,
                error.lineno,
                "site payload manifest is not valid JSON: %s; fix config/site_payload.json"
                % check_workflows.short_text(error.msg, 120),
                repo_name,
            )
        ]
    contracts = doc.get("contracts") if isinstance(doc, dict) else None
    if not isinstance(contracts, list) or not contracts:
        return [
            finding_tuple(
                MANIFEST_REL,
                _line_with(text, '"contracts"') or 1,
                "site payload manifest must be a JSON object with a non-empty contracts "
                "list; restore config/site_payload.json",
                repo_name,
            )
        ]
    findings = []
    for index, entry in enumerate(contracts, 1):
        if not isinstance(entry, dict):
            findings.append(
                finding_tuple(
                    MANIFEST_REL,
                    _line_with(text, '"contracts"') or 1,
                    "site payload contract %d is not an object; fix config/site_payload.json"
                    % index,
                    repo_name,
                )
            )
            continue
        for key in REQUIRED_CONTRACT_KEYS:
            value = entry.get(key)
            if not isinstance(value, str) or not value.strip():
                findings.append(
                    finding_tuple(
                        MANIFEST_REL,
                        _line_with(text, '"%s"' % key) or 1,
                        "site payload contract %d is missing text field %s; fix "
                        "config/site_payload.json" % (index, key),
                        repo_name,
                    )
                )
        for key in ("site_commit", "site_blob_sha"):
            value = entry.get(key)
            if isinstance(value, str) and value.strip() and not HEX40.match(value):
                findings.append(
                    finding_tuple(
                        MANIFEST_REL,
                        _line_with(text, '"%s"' % key) or 1,
                        "site payload contract %d field %s must be a 40-character "
                        "lowercase hex SHA; refresh the fixture and manifest pin together"
                        % (index, key),
                        repo_name,
                    )
                )
        if any(
            not isinstance(entry.get(key), str) or not entry.get(key).strip()
            for key in ("site_repo", "site_path", "site_commit", "site_blob_sha", "fixture")
        ):
            continue
        findings.extend(_fixture_findings(root, entry, text, index, repo_name))
    return findings


def _script_findings(root, repo_name):
    _, data, problem = _read_bytes(root, SCRIPT_REL, repo_name)
    if problem:
        return [
            finding_tuple(
                SCRIPT_REL,
                1,
                "site payload check script %s; restore scripts/check_site_payload.py with "
                "the live drift check" % problem,
                repo_name,
            )
        ]
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return [
            finding_tuple(
                SCRIPT_REL,
                1,
                "site payload check script is not UTF-8; restore scripts/check_site_payload.py",
                repo_name,
            )
        ]
    findings = []
    for marker in REQUIRED_SCRIPT_MARKERS:
        if marker not in text:
            findings.append(
                finding_tuple(
                    SCRIPT_REL,
                    1,
                    "site payload check script is missing %s; restore the live drift "
                    "check, never weaken it to hide drift" % marker,
                    repo_name,
                )
            )
    return findings


def _test_file_findings(root, repo_name):
    _, data, problem = _read_bytes(root, TESTS_REL, repo_name)
    if problem:
        return [
            finding_tuple(
                TESTS_REL,
                1,
                "site payload tests %s; restore tests/test_site_payload.py with the "
                "stale-fixture break tests" % problem,
                repo_name,
            )
        ]
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return [
            finding_tuple(
                TESTS_REL,
                1,
                "site payload tests are not UTF-8; restore tests/test_site_payload.py",
                repo_name,
            )
        ]
    findings = []
    for name in REQUIRED_TEST_CLASSES:
        if _line_with(text, "class %s" % name) == 0:
            findings.append(
                finding_tuple(
                    TESTS_REL,
                    1,
                    "site payload tests are missing class %s; restore it" % name,
                    repo_name,
                )
            )
    for name in REQUIRED_TESTS:
        if _line_with(text, "def %s(" % name) == 0:
            findings.append(
                finding_tuple(
                    TESTS_REL,
                    1,
                    "site payload tests are missing break test %s; restore it" % name,
                    repo_name,
                )
            )
    return findings


def _workflow_findings(root, repo_name):
    path = os.path.join(root, *WORKFLOW_REL.split("/"))
    if not os.path.isfile(path) or not _inside(root, path):
        return [
            finding_tuple(
                WORKFLOW_REL,
                1,
                "site payload drift workflow is missing; restore the workflow that runs "
                "scripts/check_site_payload.py --live on push and schedule",
                repo_name,
            )
        ]
    try:
        text = check_workflows.read_workflow_file(path)
        doc = check_workflows.load_yaml(text)
    except Exception:  # noqa: BLE001 - P43 reports parse and read errors
        return []
    if check_workflows.workflow_structure_problem(doc):
        return []
    findings = []
    triggers = doc.data.get("on") if isinstance(doc.data, dict) else None
    if not isinstance(triggers, dict) or "schedule" not in triggers:
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                doc.line(("on",), 1),
                "site payload drift workflow has no schedule trigger; restore the daily "
                "live check that runs scripts/check_site_payload.py --live",
                repo_name,
            )
        )
    if not isinstance(triggers, dict) or "push" not in triggers:
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                doc.line(("on",), 1),
                "site payload drift workflow has no push trigger; restore the main push "
                "live check that runs scripts/check_site_payload.py --live",
                repo_name,
            )
        )
    jobs = doc.data.get("jobs") if isinstance(doc.data, dict) else None
    invocation = None
    has_live = False
    if isinstance(jobs, dict):
        for job_name, job in jobs.items():
            if not isinstance(job, dict):
                continue
            steps = job.get("steps")
            if not isinstance(steps, list):
                continue
            for step in steps:
                if not isinstance(step, dict):
                    continue
                run = check_workflows.run_text(step)
                cleaned = "\n".join(
                    line for line in run.splitlines() if not line.lstrip().startswith("#")
                )
                if "check_site_payload.py" not in cleaned:
                    continue
                if invocation is None:
                    invocation = job_name
                if "--live" in cleaned:
                    has_live = True
    if invocation is None:
        line = doc.line(("jobs",), 1)
        if isinstance(jobs, dict) and jobs:
            first_job = next(iter(jobs))
            line = doc.line(("jobs", first_job), line)
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                line,
                "site payload drift workflow does not run scripts/check_site_payload.py; "
                "run it with --live on push and schedule",
                repo_name,
            )
        )
    elif not has_live:
        line = _line_with(text, "check_site_payload.py") or doc.line(
            ("jobs", invocation), doc.line(("jobs",), 1)
        )
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                line,
                "site payload drift workflow runs scripts/check_site_payload.py without "
                "--live; restore the live drift check, never weaken it",
                repo_name,
            )
        )
    return findings


def check_findings(root, repo_name=""):
    """Return every P71 finding in one checkout as tuples."""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ValueError("%s is not a directory." % root)
    if not applies(root):
        return []
    findings = _manifest_findings(root, repo_name)
    findings.extend(_script_findings(root, repo_name))
    findings.extend(_test_file_findings(root, repo_name))
    findings.extend(_workflow_findings(root, repo_name))
    unique, seen = [], set()
    for item in findings:
        key = (item[0], item[1], item[2], item[3])
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    unique.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    return unique


def check(root, repo_name=""):
    """Return a list of finding lines in the format the checker uses."""
    return [
        "%s:%d: %s %s" % item for item in check_findings(root, repo_name)
    ]


def main(argv=None):
    parser = check_workflows.PlainArgumentParser(
        description="Check the site payload fixture and live drift guard (P71, K-67)."
    )
    parser.add_argument("root", nargs="?", default=".", help="root of the repository to check")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    try:
        args = parser.parse_args(argv)
    except ValueError as error:
        print("Error: %s" % check_workflows.short_text(error, 240), file=sys.stderr)
        return 1
    root = os.path.abspath(args.root)
    repo_name = args.repo_name or os.path.basename(os.path.normpath(root))
    try:
        findings = check_findings(root, repo_name)
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        print(failed(error))
        print("1 findings")
        return 1
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
