#!/usr/bin/env python3
"""Fetch fresh job lists and logs for the runs that were still 'new' in the
2026-12-18 red-runs audit artifact. Temporary evidence collector; no repository
files are changed except the committed snapshot on the temp branch."""

from __future__ import annotations

import collections
import datetime as dt
import gzip
import io
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import quota_failure
import red_runs

API = "https://api.github.com"
ARTIFACT_ID = "17195012134"
OUT = os.path.join(ROOT, "red-runs-evidence.json.gz")


class ArtifactClient:
    def __init__(self, token):
        self.token = token

    def headers(self):
        return {
            "Accept": "application/vnd.github+json",
            "User-Agent": "kingvacua-red-runs-evidence",
            "X-GitHub-Api-Version": "2022-11-28",
            "Authorization": "Bearer " + self.token,
        }

    def download_artifact(self, repo, artifact_id):
        url = "%s/repos/%s/actions/artifacts/%s/zip" % (API, repo, artifact_id)
        req = urllib.request.Request(url, headers=self.headers(), method="GET")
        opener = urllib.request.build_opener(red_runs._NoRedirect())
        try:
            with opener.open(req, timeout=90) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            location = (error.headers or {}).get("Location")
            if error.code in (301, 302, 303, 307, 308) and location:
                target = urllib.parse.urljoin(url, location)
                redirect = urllib.request.Request(
                    target, headers={"User-Agent": "kingvacua-red-runs-evidence"}
                )
                with urllib.request.urlopen(redirect, timeout=90) as response:
                    return response.read()
            raise


def call_with_retry(fn, *args, **kwargs):
    attempts = 0
    while True:
        try:
            return fn(*args, **kwargs)
        except red_runs.RateLimitError as error:
            attempts += 1
            if attempts > 3:
                raise
            wait = error.retry_after or 10
            wait = max(1, min(int(wait), 60))
            print("rate limit; waiting %ds: %s" % (wait, error), flush=True)
            time.sleep(wait)


def excerpt_lines(text, limit=80, max_chars=6000):
    lines = [quota_failure.clean_log_line(raw) for raw in str(text or "").splitlines()]
    lines = [line for line in lines if line]
    picked = lines[-limit:]
    out = "\n".join(picked)
    if len(out) > max_chars:
        out = out[-max_chars:]
    return out


def main():
    token = (os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or "").strip()
    repo_self = os.environ.get("GITHUB_REPOSITORY") or "KingVacua/pre-push-audit"
    if not token:
        raise SystemExit("no GH_TOKEN or GITHUB_TOKEN in environment")
    artifact = ArtifactClient(token)
    print("downloading artifact %s for %s" % (ARTIFACT_ID, repo_self), flush=True)
    blob = artifact.download_artifact(repo_self, ARTIFACT_ID)
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        names = zf.namelist()
        print("artifact files:", names, flush=True)
        report = json.loads(zf.read("red-runs.json").decode("utf-8"))

    causes = red_runs.load_causes(os.path.join(ROOT, "plans", "knowledge", "ci-causes.md"))
    client = red_runs.Client(token)

    targets = []
    for gi, group in enumerate(report.get("groups", [])):
        keys = group.get("cause_keys") or []
        if keys == ["new"]:
            for run in group.get("runs", []):
                targets.append((gi, group, run))
        elif group.get("new") and "new" in keys:
            for run in group.get("runs", []):
                if (run.get("cause") or {}).get("key") == "new":
                    targets.append((gi, group, run))

    print("target runs:", len(targets), flush=True)
    records = []
    group_lookup = {}
    for index, (gi, group, source_run) in enumerate(targets, 1):
        repo = group["repo"]
        run_id = source_run["id"]
        if index == 1 or index % 25 == 0 or index == len(targets):
            print("fetching %d/%d %s run %s" % (index, len(targets), repo, run_id), flush=True)
        record = {
            "repo": repo,
            "id": run_id,
            "url": source_run.get("url") or "https://github.com/%s/actions/runs/%s" % (repo, run_id),
            "workflow_file": source_run.get("workflow_file") or group.get("workflow_file"),
            "workflow_name": source_run.get("workflow_name") or "",
            "event": source_run.get("event") or group.get("event"),
            "branch": source_run.get("branch") or "",
            "head_sha": source_run.get("head_sha") or "",
            "created_at": source_run.get("created_at") or "",
            "conclusion": source_run.get("conclusion") or "",
            "source_group": {
                "repo": repo,
                "workflow_file": group.get("workflow_file"),
                "event": group.get("event"),
                "key_line": group.get("key_line"),
                "count": group.get("count"),
                "pure_new": (group.get("cause_keys") == ["new"]),
            },
            "source_key_line": source_run.get("key_line") or "",
            "source_log_error": source_run.get("log_error") or "",
            "jobs": [],
            "job_list_error": "",
            "logs": [],
            "log_errors": [],
            "annotations": [],
            "text_bytes": 0,
        }
        jobs = []
        try:
            jobs_path = "/repos/%s/actions/runs/%s/jobs?%s" % (
                repo,
                run_id,
                urllib.parse.urlencode({"filter": "latest", "per_page": 100}),
            )
            jobs_data = call_with_retry(client.get, jobs_path)
            jobs = jobs_data.get("jobs") if isinstance(jobs_data, dict) else []
            if not isinstance(jobs, list):
                jobs = []
            for job in jobs:
                if not isinstance(job, dict):
                    continue
                steps = job.get("steps") if isinstance(job.get("steps"), list) else []
                record["jobs"].append({
                    "id": job.get("id"),
                    "name": job.get("name"),
                    "status": job.get("status"),
                    "conclusion": job.get("conclusion"),
                    "started_at": job.get("started_at"),
                    "completed_at": job.get("completed_at"),
                    "html_url": job.get("html_url"),
                    "steps": [
                        {
                            "number": step.get("number"),
                            "name": step.get("name"),
                            "status": step.get("status"),
                            "conclusion": step.get("conclusion"),
                        }
                        for step in steps
                        if isinstance(step, dict)
                        and str(step.get("conclusion") or "").lower()
                        not in ("success", "skipped")
                    ],
                })
        except red_runs.RateLimitError:
            raise
        except red_runs.ApiError as error:
            record["job_list_error"] = str(error)

        failed = [
            job for job in jobs
            if isinstance(job, dict)
            and str(job.get("conclusion") or "").lower() in quota_failure.FAILED_CONCLUSIONS
        ]
        if not failed:
            failed = [
                job for job in jobs
                if isinstance(job, dict)
                and str(job.get("conclusion") or "").lower()
                not in ("success", "skipped", "neutral", "cancelled")
            ]
        texts = []
        for job in failed:
            job_id = job.get("id")
            if job_id is None:
                continue
            try:
                raw = call_with_retry(
                    client.download, "/repos/%s/actions/jobs/%s/logs" % (repo, job_id)
                )
                text = quota_failure.decode_log(raw)
                if text:
                    text = text[:red_runs.MAX_LOG_CHARS]
                    texts.append(text)
                    record["logs"].append({
                        "job_id": job_id,
                        "job_name": job.get("name") or "",
                        "bytes": len(text.encode("utf-8")),
                        "text": text,
                    })
            except red_runs.RateLimitError:
                raise
            except red_runs.ApiError as error:
                record["log_errors"].append(str(error))

        if not texts:
            try:
                run_path = "/repos/%s/actions/runs/%s" % (repo, run_id)
                run_data = call_with_retry(client.get, run_path)
                suite_id = run_data.get("check_suite_id") if isinstance(run_data, dict) else None
                if suite_id:
                    record["annotations"] = call_with_retry(
                        client.annotations, repo, {"check_suite_id": suite_id}
                    )
            except red_runs.RateLimitError:
                raise
            except red_runs.ApiError as error:
                record["log_errors"].append(str(error))

        combined_parts = texts + (["\n".join(record["annotations"])] if record["annotations"] else [])
        text = "\n".join(combined_parts)
        record["text_bytes"] = len(text.encode("utf-8"))
        evidence_text = text
        key_line = red_runs.key_line_from_text(evidence_text)
        if not key_line and record["annotations"]:
            key_line = red_runs._one_line(record["annotations"][0])[:red_runs.MAX_KEY_LINE]
        record["key_line"] = key_line or "(no job log)"
        record["cause"] = red_runs.classify_cause(evidence_text, causes)
        record["evidence_excerpt"] = excerpt_lines(evidence_text)
        record["source_run_cause_before"] = (source_run.get("cause") or {}).get("key")
        if record["cause"].get("key") == "new":
            # keep the full per-job logs only for runs that still lack a cause
            record["full_logs"] = [item["text"] for item in record["logs"]]
        for item in record["logs"]:
            item.pop("text", None)
        records.append(record)
        group_lookup.setdefault(gi, []).append(record)

    group_summaries = []
    for gi, group in enumerate(report.get("groups", [])):
        keys = group.get("cause_keys") or []
        if not (keys == ["new"] or (group.get("new") and "new" in keys)):
            continue
        recs = group_lookup.get(gi, [])
        counts = collections.Counter(r["cause"]["key"] for r in recs)
        group_summaries.append({
            "index": gi,
            "repo": group.get("repo"),
            "workflow_file": group.get("workflow_file"),
            "event": group.get("event"),
            "key_line": group.get("key_line"),
            "count": group.get("count"),
            "pure_new": (keys == ["new"]),
            "fetched": len(recs),
            "cause_counts": dict(counts),
            "run_ids": [r["id"] for r in recs],
            "runs": [
                {
                    "id": r["id"],
                    "key_line": r["key_line"],
                    "cause": r["cause"].get("key"),
                    "cause_display": r["cause"].get("display"),
                    "log_errors": r["log_errors"],
                    "job_list_error": r["job_list_error"],
                }
                for r in recs
            ],
        })

    summary = {
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "artifact_id": ARTIFACT_ID,
        "target_runs": len(targets),
        "records": len(records),
        "group_summaries": group_summaries,
        "runs": records,
    }
    raw = json.dumps(summary, indent=1, sort_keys=True).encode("utf-8")
    with gzip.open(OUT, "wb", compresslevel=9) as handle:
        handle.write(raw)
    print(
        "wrote %s: %d bytes gzip, %d runs, %d groups"
        % (OUT, os.path.getsize(OUT), len(records), len(group_summaries)),
        flush=True,
    )
    remaining = [
        g for g in group_summaries if "new" in g["cause_counts"]
    ]
    print(
        "groups still new: %d, runs still new: %d"
        % (
            len(remaining),
            sum(g["cause_counts"].get("new", 0) for g in remaining),
        ),
        flush=True,
    )
    for g in remaining[:120]:
        print(
            "  %2d %s %s %s | %s | causes=%s"
            % (
                g["cause_counts"].get("new", 0),
                g["repo"],
                g["workflow_file"],
                g["event"],
                (g["key_line"] or "")[:80],
                g["cause_counts"],
            ),
            flush=True,
        )


if __name__ == "__main__":
    main()
