#!/usr/bin/env python3
"""Audit workflow permissions across the contract repositories.

Read-only.  For every repository in contract/contract.json this script reads
every file at `.github/workflows/` and records the workflow name, whether a
top-level `permissions:` block exists, its exact value, and every job-level
`permissions:` block.

Finding kinds:
- no block: the workflow has no top-level `permissions:` block;
- write-all: the workflow or a job sets `permissions: write-all`;
- unused write: a `write` scope has no step in the workflow that needs it;
- widened job: a job-level block grants a write scope that the top-level block
  does not grant;
- untrusted checkout: `pull_request_target` or `workflow_run` is combined with
  a checkout step.

Report mode prints one summary line and one Markdown table and exits 0.
`--check` exits 1 only on the two hard kinds: write-all and untrusted checkout.
The script never edits another repository, a workflow, a run or an issue.

Usage:
    python3 scripts/permissions_audit.py [--contract contract/contract.json]
    python3 scripts/permissions_audit.py --check
    python3 scripts/permissions_audit.py --clones clones --check
    python3 scripts/permissions_audit.py --repo KingVacua/Orca
    python3 scripts/permissions_audit.py --json
    python3 scripts/permissions_audit.py --check-repo KingVacua/pre-push-audit --snapshot data/permissions-audit.json
    python3 scripts/permissions_audit.py --check-repo KingVacua/pre-push-audit --snapshot data/permissions-audit.json --write-snapshot

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONTRACT = os.path.join(HERE, "..", "contract", "contract.json")
DEFAULT_SNAPSHOT = os.path.join(HERE, "..", "data", "permissions-audit.json")
DEFAULT_RATCHET_REPO = "KingVacua/pre-push-audit"
sys.path.insert(0, HERE)

import check_job_permissions as job_permissions  # noqa: E402
import schedule_map  # noqa: E402
import workflow_text  # noqa: E402

KINDS = (
    "no block",
    "write-all",
    "unused write",
    "widened job",
    "untrusted checkout",
)
HARD_KINDS = {"write-all", "untrusted checkout"}
WRITE_METHOD_RE = re.compile(
    r"""(?i)(?:\bPOST\b|\bPATCH\b|\bPUT\b|\bDELETE\b"""
    r"""|-X\s*(?:POST|PATCH|PUT|DELETE)\b"""
    r"""|\.(?:post|patch|put|delete)\s*\("""
    r"""|method\s*[:=]\s*["'](?:post|patch|put|delete)["'])"""
)
API_PATH_RE = re.compile(
    r"""(?i)(?:https?://[^\s"']*|/repos/[^\s"']*|(?:gh\s+api|curl)[^\n]*)"""
)
ISSUE_PATH_RE = re.compile(r"""(?i)/(?:issues|labels)(?:[/?#"'\s]|$)""")
PULL_PATH_RE = re.compile(r"""(?i)/pulls(?:[/?#"'\s]|$)""")
CONTENTS_PATH_RE = re.compile(
    r"""(?i)/(?:contents|git/(?:refs|commits|tags))(?:[/?#"'\s]|$)"""
)
PACKAGES_PATH_RE = re.compile(r"""(?i)/packages(?:[/?#"'\s]|$)""")
ACTIONS_ARTIFACT_RE = re.compile(
    r"""(?i)/(?:actions/(?:artifacts|runs/[^/\s"']+/artifacts))(?:[/?#"'\s]|$)"""
)
CHECKS_PATH_RE = re.compile(r"""(?i)/check-runs(?:[/?#"'\s]|$)""")
DEPLOYMENTS_PATH_RE = re.compile(r"""(?i)/deployments(?:[/?#"'\s]|$)""")
STATUSES_PATH_RE = re.compile(r"""(?i)/statuses(?:[/?#"'\s]|$)""")

GH_ISSUE_WRITE_RE = re.compile(
    r"""(?i)\bgh\s+(?:issue|label)\s+(?:create|edit|delete|close|reopen|comment|lock|unlock|transfer|pin|unpin|clone)\b"""
)
GH_PR_WRITE_RE = re.compile(
    r"""(?i)\bgh\s+pr\s+(?:create|edit|close|reopen|merge|comment|review|ready|lock|unlock)\b"""
)
GH_CONTENTS_WRITE_RE = re.compile(
    r"""(?i)(?:\bgit\s+(?:commit|push|tag)\b|\bgh\s+release\s+(?:create|upload|edit|delete)\b)"""
)
GH_ACTIONS_WRITE_RE = re.compile(
    r"""(?i)(?:\bgh\s+(?:workflow\s+(?:run|enable|disable)|run\s+(?:rerun|cancel|delete))\b)"""
)
PACKAGE_COMMAND_RE = re.compile(
    r"""(?i)\b(?:npm\s+publish|twine\s+upload|docker\s+push|podman\s+push|"""
    r"""cargo\s+publish|gem\s+push|nuget\s+push|dotnet\s+nuget\s+push)\b|"""
    r"""\bmvn\b[^\n]*\bdeploy\b|https?://[^\s"']*(?:ghcr\.io|pkg\.github\.com)"""
)
OIDC_USE_RE = re.compile(
    r"""(?i)(?:configure-aws-credentials|google-github-actions/auth|azure/login|"""
    r"""hashicorp/vault-action|sigstore/cosign-installer|docker/build-push-action)@"""
)
OIDC_TEXT_RE = re.compile(
    r"""(?i)(?:ACTIONS_ID_TOKEN_REQUEST_(?:URL|TOKEN)|getIDToken\b|id-token|oidc)"""
)
DELETE_ARTIFACT_USE_RE = re.compile(r"(?i)(?:delete-artifact|delete-artifacts)@")
DELETE_ARTIFACT_API_RE = re.compile(
    r"""(?i)DELETE\b[^\n]*(?:actions/artifacts|actions/runs/[^\s"']+/artifacts)"""
)
ISSUE_USE_RE = re.compile(
    r"""(?i)^(?:actions-ecosystem/action-add-labels|actions-ecosystem/action-remove-labels|"""
    r"""peter-evans/create-issue-from-file|imjohnbo/issue-bot|"""
    r"""JasonEtco/create-an-issue|stefanbuck/github-issue-parser|"""
    r"""secrets-in-issues|.*issue.*)@"""
)
RELEASE_USE_RE = re.compile(
    r"""(?i)^(?:actions/create-release|softprops/action-gh-release|"""
    r"""ncipollo/release-action|actions/upload-release-asset|"""
    r"""google-github-actions/release-please-action)@"""
)
PAGES_USE_RE = re.compile(
    r"""(?i)^actions/(?:configure-pages|deploy-pages|upload-pages-artifact)@"""
)
CHECKOUT_USE_RE = re.compile(r"(?i)^actions/checkout(?:@|$)")


def short_reason(error, limit=240):
    text = " ".join(str(error).split())
    if len(text) > limit:
        text = text[: max(0, limit - 3)].rstrip() + "..."
    return text


def load_contract(path):
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as error:
        raise ValueError("cannot read contract %s: %s" % (path, short_reason(error)))
    repos = data.get("repos") if isinstance(data, dict) else None
    if not isinstance(repos, dict) or not repos:
        raise ValueError("contract %s has no repos object" % path)
    return sorted(str(name) for name in repos)


def _events(value):
    if isinstance(value, str):
        return {value}
    if isinstance(value, list):
        return {item for item in value if isinstance(item, str)}
    if isinstance(value, dict):
        return {str(key) for key in value}
    return set()


def exact_permissions(value):
    """Return the exact value of one permissions key for display."""
    if value is None:
        return "null"
    if isinstance(value, dict):
        if not value:
            return "{}"
        return ", ".join("%s: %s" % (key, value[key]) for key in sorted(value))
    return str(value)


def _format_finding(finding):
    return finding["kind"] if not finding.get("detail") else "%s: %s" % (
        finding["kind"],
        finding["detail"],
    )


def _has_write_marker(text):
    return bool(WRITE_METHOD_RE.search(text))


def _step_text(step):
    parts = [str(step.get("uses") or ""), workflow_text.run_text(step)]
    with_node = step.get("with")
    if isinstance(with_node, dict):
        parts.extend(str(value) for value in with_node.values())
    elif with_node is not None:
        parts.append(str(with_node))
    return "\n".join(parts)


def _step_uses(step):
    return str(step.get("uses") or "").strip().lower()


def step_needs(step):
    """Return the set of write scopes a step can use."""
    needs = set()
    if not isinstance(step, dict):
        return needs
    uses = str(step.get("uses") or "").strip()
    uses_lower = uses.lower()
    run = workflow_text.run_text(step)
    text = _step_text(step)

    if ISSUE_USE_RE.match(uses) or GH_ISSUE_WRITE_RE.search(run):
        needs.add("issues")
    if GH_PR_WRITE_RE.search(run) or any(
        token in uses_lower for token in ("pull-request", "pr-comment", "automerge")
    ):
        needs.add("pull-requests")
    if RELEASE_USE_RE.match(uses) or GH_CONTENTS_WRITE_RE.search(run):
        needs.add("contents")
    if PACKAGE_COMMAND_RE.search(text) or (
        "docker/build-push-action" in uses_lower
        or "gh-action-pypi-publish" in uses_lower
        or "npm-publish" in uses_lower
    ):
        needs.add("packages")
    if OIDC_USE_RE.search(uses) or OIDC_TEXT_RE.search(text):
        needs.add("id-token")
    if DELETE_ARTIFACT_USE_RE.search(uses) or DELETE_ARTIFACT_API_RE.search(run):
        needs.add("actions")
    if PAGES_USE_RE.match(uses):
        needs.add("pages")

    if _has_write_marker(run):
        # API paths with a write method justify the matching scope.
        if ISSUE_PATH_RE.search(run):
            needs.add("issues")
        if PULL_PATH_RE.search(run):
            needs.add("pull-requests")
        if CONTENTS_PATH_RE.search(run):
            needs.add("contents")
        if PACKAGES_PATH_RE.search(run):
            needs.add("packages")
        if ACTIONS_ARTIFACT_RE.search(run):
            needs.add("actions")
        if CHECKS_PATH_RE.search(run):
            needs.add("checks")
        if DEPLOYMENTS_PATH_RE.search(run):
            needs.add("deployments")
        if STATUSES_PATH_RE.search(run):
            needs.add("statuses")
    if "github-script" in uses_lower:
        if re.search(r"(?i)issues\.(?:create|update|createComment|addLabels|removeLabel|lock)", text):
            needs.add("issues")
        if re.search(r"(?i)pulls\.(?:create|update|merge|createReview|createComment)", text):
            needs.add("pull-requests")
        if re.search(
            r"(?i)repos\.(?:createOrUpdateFileContents|deleteFile|merge|createRelease|updateRelease)",
            text,
        ):
            needs.add("contents")
        if re.search(r"(?i)actions\.(?:deleteArtifact|cancelWorkflowRun|reRunWorkflow)", text):
            needs.add("actions")
        if re.search(r"(?i)checks\.(?:create|update)", text):
            needs.add("checks")
    if GH_ACTIONS_WRITE_RE.search(run):
        needs.add("actions")
    if "docker/login-action" in uses_lower or "actions/setup-node" in uses_lower or "actions/setup-python" in uses_lower:
        # These actions alone do not publish a package or need a package write.
        needs.discard("packages")
    return needs


def _workflow_findings(record, data, doc, events, all_needs):
    top_present = "permissions" in data
    if not top_present:
        record["findings"].append(
            {
                "kind": "no block",
                "scope": None,
                "job": None,
                "detail": "no top-level permissions block",
                "message": "Add `permissions: {}` or the read-only scopes the workflow needs at top level.",
            }
        )
        top = None
    else:
        top = job_permissions.parse_permissions(data.get("permissions"))
        if top == "write-all":
            record["findings"].append(
                {
                    "kind": "write-all",
                    "scope": None,
                    "job": None,
                    "detail": "top-level permissions: write-all",
                    "message": "Replace `permissions: write-all` with `permissions: {}` and grant only the scopes each job uses.",
                }
            )
        elif isinstance(top, dict):
            for scope in sorted(top):
                if top[scope] == "write" and scope not in all_needs:
                    record["findings"].append(
                        {
                            "kind": "unused write",
                            "scope": scope,
                            "job": None,
                            "detail": "top-level %s: write" % scope,
                            "message": "No step in this workflow uses a `%s` write; remove `%s: write` or change it to `%s: read`." % (scope, scope, scope),
                        }
                    )

    jobs = data.get("jobs") if isinstance(data.get("jobs"), dict) else {}
    for job_name in sorted(jobs):
        job = jobs.get(job_name)
        if not isinstance(job, dict):
            continue
        if "permissions" in job:
            raw_job = job.get("permissions")
            record["job_permissions"].append(
                {"job": str(job_name), "permissions": exact_permissions(raw_job)}
            )
            own = job_permissions.parse_permissions(raw_job)
            if own == "write-all":
                record["findings"].append(
                    {
                        "kind": "write-all",
                        "scope": None,
                        "job": str(job_name),
                        "detail": "job %s permissions: write-all" % job_name,
                        "message": "Replace job `%s` `permissions: write-all` with the smallest scopes it uses." % job_name,
                    }
                )
            elif isinstance(own, dict):
                for scope in sorted(own):
                    if own[scope] == "write" and scope not in all_needs:
                        record["findings"].append(
                            {
                                "kind": "unused write",
                                "scope": scope,
                                "job": str(job_name),
                                "detail": "job %s %s: write" % (job_name, scope),
                                "message": "No step in job `%s` uses a `%s` write; remove `%s: write` or change it to `%s: read`." % (job_name, scope, scope, scope),
                            }
                        )
            if top is not None and top != "write-all":
                widened = []
                if own == "write-all":
                    widened.append("all")
                elif isinstance(own, dict):
                    for scope in sorted(own):
                        if own[scope] != "write":
                            continue
                        if top == "read-all" or (isinstance(top, dict) and top.get(scope) != "write"):
                            widened.append(scope)
                for scope in widened:
                    record["findings"].append(
                        {
                            "kind": "widened job",
                            "scope": scope,
                            "job": str(job_name),
                            "detail": "job %s widens %s to write" % (job_name, scope),
                            "message": "Top-level permissions do not grant `%s: write`; keep the job at read or grant `%s: write` at top level with evidence." % (scope, scope),
                        }
                    )

    if events & {"pull_request_target", "workflow_run"}:
        trigger = "pull_request_target" if "pull_request_target" in events else "workflow_run"
        checkout_job = None
        checkout_ref = ""
        for job_name, index, step, _path in workflow_text.steps_of(doc):
            if not CHECKOUT_USE_RE.match(_step_uses(step)):
                continue
            checkout_job = str(job_name)
            with_node = step.get("with") if isinstance(step.get("with"), dict) else {}
            checkout_ref = str(with_node.get("ref") or "")
            break
        if checkout_job is not None:
            record["findings"].append(
                {
                    "kind": "untrusted checkout",
                    "scope": None,
                    "job": checkout_job,
                    "detail": "%s with checkout in job %s%s" % (
                        trigger,
                        checkout_job,
                        " ref=%s" % checkout_ref if checkout_ref else "",
                    ),
                    "message": "`%s` checks out code in job `%s`; use `pull_request` or check out only trusted base code." % (trigger, checkout_job),
                }
            )
    return record


def audit_files(repo, files):
    """Return workflow permission records for one repository from path -> bytes."""
    records = []
    for rel in sorted(files):
        raw = files[rel]
        name = os.path.splitext(os.path.basename(rel))[0]
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as error:
            record = _empty_record(repo, rel, name)
            record["findings"].append(
                {
                    "kind": "read error",
                    "scope": None,
                    "job": None,
                    "detail": "not valid UTF-8: %s" % short_reason(error),
                    "message": "Read the workflow file as UTF-8.",
                }
            )
            records.append(record)
            continue
        try:
            doc = workflow_text.load_yaml(text, strict=True)
        except Exception as error:  # noqa: BLE001 - keep the file visible
            record = _empty_record(repo, rel, name)
            record["findings"].append(
                {
                    "kind": "read error",
                    "scope": None,
                    "job": None,
                    "detail": "cannot parse workflow YAML: %s" % short_reason(error),
                    "message": "Fix the workflow YAML so permissions can be audited.",
                }
            )
            records.append(record)
            continue
        data = doc.data if isinstance(doc.data, dict) else {}
        workflow_name = data.get("name")
        if not isinstance(workflow_name, str) or not workflow_name.strip():
            workflow_name = name
        record = _empty_record(repo, rel, workflow_name.strip())
        record["permissions_present"] = "permissions" in data
        record["permissions"] = (
            exact_permissions(data.get("permissions")) if "permissions" in data else None
        )
        all_needs = set()
        for _job_name, _index, step, _path in workflow_text.steps_of(doc):
            all_needs |= step_needs(step)
        _workflow_findings(record, data, doc, _events(data.get("on")), all_needs)
        records.append(record)
    return records


def _empty_record(repo, rel, name):
    return {
        "repo": repo,
        "file": rel,
        "name": name,
        "permissions_present": False,
        "permissions": None,
        "job_permissions": [],
        "findings": [],
    }


def _read_error_record(repo, rel, message):
    record = _empty_record(repo, rel, "(unreadable workflow files)")
    record["findings"].append(
        {
            "kind": "read error",
            "scope": None,
            "job": None,
            "detail": message,
            "message": "Read the repository workflows and rerun the audit.",
        }
    )
    return record


def scan_local(repo, root):
    files, errors = schedule_map.local_workflow_files(root)
    records = audit_files(repo, files)
    if errors:
        for error in errors:
            records.append(
                _read_error_record(
                    repo,
                    error.get("file", "-"),
                    str(error.get("message") or "cannot read workflow"),
                )
            )
    return records


class Client:
    """Small read-only GitHub tarball client."""

    def __init__(self, token=None, base="https://api.github.com", timeout=30):
        self._client = schedule_map.Client(token=token, base=base, timeout=timeout)

    def get_tarball(self, repo):
        return self._client.get_tarball(repo)


def scan_api(repo, client):
    try:
        payload = client.get_tarball(repo)
        files = schedule_map.tarball_workflow_files(bytes(payload))
    except Exception as error:  # noqa: BLE001 - one unreadable repo stays visible
        return [_read_error_record(repo, "-", short_reason(error))]
    return audit_files(repo, files)


def _counts(records):
    counts = {kind: 0 for kind in KINDS}
    for record in records:
        for finding in record["findings"]:
            kind = finding.get("kind")
            if kind in counts:
                counts[kind] += 1
    return counts


def summary_line(records, repos):
    counts = _counts(records)
    total = sum(counts.values())
    workflows = sum(1 for record in records if record["file"] != "-" or record["name"] != "(unreadable workflow files)")
    return (
        "Permissions audit: %d workflows across %d repos; %d findings: "
        "%d no block, %d write-all, %d unused write, %d widened job, "
        "%d untrusted checkout."
        % (
            workflows,
            repos,
            total,
            counts["no block"],
            counts["write-all"],
            counts["unused write"],
            counts["widened job"],
            counts["untrusted checkout"],
        )
    )


def _cell(value):
    return str(value).replace("|", "\\|").replace("\n", " ")


def _findings_cell(record):
    if not record["findings"]:
        return "-"
    return "; ".join(_format_finding(finding) for finding in record["findings"])


def table_lines(records):
    ordered = sorted(records, key=lambda item: (item["repo"], item["file"]))
    lines = [
        "| Repo | Workflow file | Name | Top permissions | Job permissions | Findings |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for record in ordered:
        tops = record["permissions"] if record["permissions_present"] else "(missing)"
        jobs = ", ".join(
            "%s=%s" % (item["job"], item["permissions"])
            for item in record["job_permissions"]
        ) or "-"
        lines.append(
            "| %s | %s | %s | %s | %s | %s |"
            % (
                _cell(record["repo"]),
                _cell(record["file"]),
                _cell(record["name"]),
                _cell(tops),
                _cell(jobs),
                _cell(_findings_cell(record)),
            )
        )
    return lines


def build_report(records, repos=None):
    counts = _counts(records)
    if repos is None:
        repos = len({record["repo"] for record in records})
    workflows = sum(
        1
        for record in records
        if not (record["file"] == "-" and record["name"] == "(unreadable workflow files)")
    )
    return {
        "schema_version": 1,
        "summary": {
            "workflows": workflows,
            "repos": repos,
            "findings": sum(counts.values()),
            **{kind.replace(" ", "_").replace("-", "_"): counts[kind] for kind in KINDS},
        },
        "summary_line": summary_line(records, repos),
        "workflows": records,
    }


def snapshot_entry(record, finding):
    """Return the stable snapshot shape for one finding."""
    return {
        "file": str(record.get("file") or ""),
        "kind": str(finding.get("kind") or ""),
        "job": finding.get("job"),
        "scope": finding.get("scope"),
        "detail": str(finding.get("detail") or ""),
    }


def snapshot_key(entry):
    return (
        str(entry.get("file") or ""),
        str(entry.get("kind") or ""),
        str(entry.get("job") or ""),
        str(entry.get("scope") or ""),
        str(entry.get("detail") or ""),
    )


def snapshot_entries(records, repo):
    """Return every finding for one repository in stable sorted order."""
    entries = []
    for record in records:
        if record.get("repo") != repo:
            continue
        for finding in record.get("findings") or []:
            entry = snapshot_entry(record, finding)
            if entry["kind"]:
                entries.append(entry)
    entries.sort(key=snapshot_key)
    return entries


def load_snapshot(path):
    """Read a ratchet snapshot; return (repo, entries) or raise ValueError."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except OSError as error:
        raise ValueError("cannot read snapshot %s: %s" % (path, short_reason(error)))
    except ValueError as error:
        raise ValueError("invalid snapshot %s: %s" % (path, short_reason(error)))
    if not isinstance(data, dict) or not isinstance(data.get("findings"), list):
        raise ValueError("invalid snapshot %s: no findings list" % path)
    repo = data.get("repo")
    findings = []
    for item in data["findings"]:
        if not isinstance(item, dict) or not item.get("kind"):
            raise ValueError("invalid snapshot %s: bad finding entry" % path)
        findings.append(
            {
                "file": str(item.get("file") or ""),
                "kind": str(item.get("kind") or ""),
                "job": item.get("job"),
                "scope": item.get("scope"),
                "detail": str(item.get("detail") or ""),
            }
        )
    return (str(repo) if repo else None), findings


def write_snapshot(path, repo, entries):
    parent = os.path.dirname(os.path.abspath(path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
    payload = {
        "schema_version": 1,
        "repo": repo,
        "findings": sorted(entries, key=snapshot_key),
    }
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, sort_keys=True)
        handle.write("\n")


def ratchet_compare(records, repo, snapshot_repo, known):
    """Return (current, new, removed) lists for one repository."""
    current = snapshot_entries(records, repo)
    known_keys = {snapshot_key(entry) for entry in known}
    current_keys = {snapshot_key(entry) for entry in current}
    new = [entry for entry in current if snapshot_key(entry) not in known_keys]
    removed = [entry for entry in known if snapshot_key(entry) not in current_keys]
    return current, new, removed


def _ratchet_label(entry):
    finding = {"kind": entry.get("kind") or "", "detail": entry.get("detail") or ""}
    return "%s: %s" % (entry.get("file") or "-", _format_finding(finding))


def main(argv=None, client=None):
    parser = argparse.ArgumentParser(
        description="Audit workflow permissions across contract repositories."
    )
    parser.add_argument("--contract", default=DEFAULT_CONTRACT)
    parser.add_argument("--clones", default=None, help="directory of local repo checkouts")
    parser.add_argument("--checkout", default=None, help="local checkout path for one repository")
    parser.add_argument("--repo", default=None, help="one repository owner/name")
    parser.add_argument("--check", action="store_true", help="exit 1 on hard findings")
    parser.add_argument("--json", action="store_true", help="print JSON instead of the table")
    parser.add_argument(
        "--check-repo",
        nargs="?",
        const="__default__",
        default=None,
        metavar="REPO",
        help="fail when this repo gains a finding not in --snapshot (default: %s)" % DEFAULT_RATCHET_REPO,
    )
    parser.add_argument(
        "--snapshot",
        default=DEFAULT_SNAPSHOT,
        help="ratchet snapshot path (default: data/permissions-audit.json)",
    )
    parser.add_argument(
        "--write-snapshot",
        action="store_true",
        help="write current findings for the ratchet repo to --snapshot",
    )
    args = parser.parse_args(argv)
    ratchet_repo = args.check_repo
    if ratchet_repo == "__default__":
        ratchet_repo = args.repo or DEFAULT_RATCHET_REPO
    snapshot_repo = ratchet_repo or args.repo
    if args.write_snapshot and not snapshot_repo:
        print("Error: --write-snapshot needs --check-repo or --repo", file=sys.stderr)
        return 2
    try:
        repos = load_contract(args.contract)
    except ValueError as error:
        print("Error: %s" % short_reason(error), file=sys.stderr)
        return 2
    if args.checkout and not args.repo and ratchet_repo:
        args.repo = ratchet_repo
    if args.repo:
        if args.repo not in repos:
            print("Error: %s is not in the contract" % args.repo, file=sys.stderr)
            return 2
        repos = [args.repo]
    if ratchet_repo and ratchet_repo not in repos:
        print(
            "Error: ratchet repo %s is not in the scanned repositories" % ratchet_repo,
            file=sys.stderr,
        )
        return 2
    client = client or Client()
    records = []
    for repo in repos:
        if args.checkout:
            root = os.path.abspath(args.checkout)
            if not os.path.isdir(root):
                records.append(
                    _read_error_record(repo, "-", "no local checkout at %s" % args.checkout)
                )
                continue
            records.extend(scan_local(repo, root))
        elif args.clones:
            root = find_clone(os.path.abspath(args.clones), repo)
            if root is None:
                records.append(_read_error_record(repo, "-", "no local clone found in %s" % args.clones))
                continue
            records.extend(scan_local(repo, root))
        else:
            records.extend(scan_api(repo, client))
    report = build_report(records, len(repos))
    ratchet = None
    written = False
    written_line = ""
    if args.write_snapshot:
        entries = snapshot_entries(records, snapshot_repo)
        try:
            write_snapshot(args.snapshot, snapshot_repo, entries)
        except OSError as error:
            print("Error: cannot write snapshot %s: %s" % (args.snapshot, short_reason(error)), file=sys.stderr)
            return 2
        written = True
        written_line = (
            "Permissions snapshot written: %s (%d findings for %s)."
            % (args.snapshot, len(entries), snapshot_repo)
        )
    ratchet_failed = False
    if ratchet_repo:
        try:
            snapshot_repo_name, known = load_snapshot(args.snapshot)
        except ValueError as error:
            print("Error: %s" % short_reason(error), file=sys.stderr)
            return 1 if "cannot read snapshot" in str(error) else 2
        if snapshot_repo_name and snapshot_repo_name != ratchet_repo:
            print(
                "Error: snapshot %s is for %s, not %s"
                % (args.snapshot, snapshot_repo_name, ratchet_repo),
                file=sys.stderr,
            )
            return 2
        current, new, removed = ratchet_compare(records, ratchet_repo, snapshot_repo_name, known)
        ratchet = {
            "repo": ratchet_repo,
            "known": len(known),
            "current": len(current),
            "new": new,
            "removed": removed,
        }
        ratchet_failed = bool(new)
    if args.json:
        if ratchet is not None:
            report["ratchet"] = ratchet
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(report["summary_line"])
        for line in table_lines(records):
            print(line)
        if written:
            print(written_line)
        if ratchet is not None:
            print(
                "Permissions ratchet: %s has %d known findings, %d new, %d removed."
                % (ratchet_repo, len(known), len(new), len(removed))
            )
            for entry in new:
                print("  new: %s" % _ratchet_label(entry))
            if removed:
                print("  Run with --write-snapshot to record the %d removed finding(s)." % len(removed))
    counts = _counts(records)
    if args.check and (counts["write-all"] or counts["untrusted checkout"]):
        return 1
    if ratchet_failed:
        return 1
    return 0


def find_clone(clones, repo):
    short = repo.split("/", 1)[-1]
    for candidate in (
        os.path.join(clones, short),
        os.path.join(clones, repo.replace("/", "-")),
        os.path.join(clones, repo),
    ):
        if os.path.isdir(candidate):
            return candidate
    return None


if __name__ == "__main__":
    sys.exit(main())
