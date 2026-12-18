#!/usr/bin/env python3
"""Learn repeated failure causes from failing runs on main.

For every repository in the contract, this script reads failing workflow runs
on `main` from the last 30 days. For each failing run it reads the failed job,
the failed step and the last few error lines from that job's log. It groups
the failures by a short signature: the failing step plus the first error line,
with paths, numbers, hashes, run ids and timestamps stripped.

Each group is compared with the entries in `plans/knowledge/ci-causes.md` by a
plain keyword match. A group that matches is `known` with the entry id; a group
that does not match is `new`.

The script writes `reports/learned/{date}.md` and prints the same table in the
run summary. It never edits `plans/knowledge/ci-causes.md`: a number is a cause
only when a person writes the prevention rule. Failed runs whose failure line is
only a GitHub API rate-limit message are skipped as quota and counted separately,
so they do not become causes. When the rate limit is hit, it prints one clear
line, names what is missing, and exits 0 with the partial table.

Usage:
    python3 scripts/learn_causes.py --contract contract/contract.json
    python3 scripts/learn_causes.py --summary "$GITHUB_STEP_SUMMARY"

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

import quota_failure
import schedule_reliability

API = "https://api.github.com"
BRANCH = "main"
DEFAULT_DAYS = 30
DEFAULT_CONTRACT = os.path.join("contract", "contract.json")
DEFAULT_CAUSES = os.path.join("plans", "knowledge", "ci-causes.md")
DEFAULT_OUT_DIR = os.path.join("reports", "learned")
CAUSES_DISPLAY = "plans/knowledge/ci-causes.md"
TOKEN_ENV = "GH_TOKEN"
USER_AGENT = "kingvacua-learn-causes"
FAILED_CONCLUSIONS = {"failure", "timed_out", "cancelled", "startup_failure", "action_required"}
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
TIMESTAMP_PREFIX_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z\s*")
ISO_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?\b")
URL_RE = re.compile(r"https?://\S+")
PATH_RE = re.compile(r"(?<![\w])(?:[A-Za-z]:)?(?:[\w.@+-]+[/\\])+[\w.@+-]+(?::\d+)?")
FILE_RE = re.compile(r"\b[\w./-]+\.(?:py|yml|yaml|json|md|txt|sh|js|ts|go|rs|java|rb|ps1)\b")
HEX_RE = re.compile(r"\b(?=[0-9a-f]*\d)[0-9a-f]{7,40}\b")
NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
WORD_RE = re.compile(r"[a-z][a-z0-9_]{2,}")
ERROR_WORDS = re.compile(
    r"(?i)(\berror\b|\berrors\b|\bfailed\b|\bfailure\b|\bfailing\b|\bfail\b|"
    r"\bfatal\b|\bexception\b|\btraceback\b|\b[a-z_][a-z0-9_]*(?:error|exception)\b|"
    r"\[fail:|\btest_not_pass\b|\billegal option\b|no such file|cannot open|"
    r"cannot|refused|not found|no module|denied|rejected|unrecognized|unregistered|"
    r"::error|exit code|missing|invalid|blocked)"
)
GENERIC_ERROR_LINE_RE = re.compile(r"(?i)^process completed with exit code\s+\d+\.?$")

# Lines to ignore when choosing the error line. Add one new pattern here when
# a log shows another kind of echo, step header, setup or teardown noise,
# shell option, bare timestamp or blank line.
SKIP_LINE_PATTERNS = (
    # Blank lines and bare timestamp lines.
    re.compile(r"^\s*$"),
    re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?$"),
    # GitHub group markers, step headers and workflow progress lines.
    re.compile(r"^##\[(?:group|endgroup|debug|notice|warning)\]", re.I),
    re.compile(
        r"^(?:Run\b|Complete job name:|Set up job|Post job cleanup\.?|"
        r"Cleaning up orphan processes|Evaluate and set job outputs|Set output |"
        r"Current runner version:|Prepare |Getting action download info|"
        r"Download action repository |Syncing repository:|Working directory is |"
        r"Removing auth|Uses: |Post Run |Artifact (?:name|ID|download|book)|"
        r"With the provided path|Uploading artifact|Beginning upload|"
        r"Uploaded bytes|Finished uploading|SHA256 digest|Finalizing artifact|"
        r"Root directory input is valid!|Artifact name is valid!)",
        re.I,
    ),
    # Setup and teardown action inputs, env dumps and Node warnings.
    re.compile(
        r"^(?:shell:|with:|env:|if-no-files-found:|fetch-depth:|persist-credentials:|"
        r"repository:|token:|ssh-strict:|ssh-user:|clean:|sparse-checkout-cone-mode:|"
        r"fetch-tags:|show-progress:|lfs:|submodules:|set-safe-directory:|"
        r"allow-unsafe-pr-checkout:|name:|path:|retention-days:|compression-level:|"
        r"overwrite:|include-hidden-files:|archive:|CI_LANE:|GH_TOKEN:|"
        r"CHECKOUT_OUTCOME:|PREPARE_OUTCOME:|DEPENDENCIES_OUTCOME:|"
        r"PREFLIGHT_OUTCOME:)",
        re.I,
    ),
    re.compile(r"(?i)deprecationwarning|^\(node:\d+\)|^\(Use `node"),
    # Git fetch/checkout progress and passing unittest lines.
    re.compile(r"^\* \[new (?:branch|tag|ref)\]"),
    re.compile(r"^From https?://"),
    re.compile(r"^(?:Switched to a new branch|branch '.*' set up to track|hint:)"),
    re.compile(r"\.\.\.\s+(?:ok|skipped)\s*$"),
    re.compile(r"^(?:Ran \d+ tests? in|OK$)"),
    # Echoed shell commands and script source.
    re.compile(
        r"^(?:echo|printf|if|elif|then|else|fi|for|while|do|done|case|esac|"
        r"set|export|local|readonly|cd|mkdir|cp|mv|rm|touch|chmod|exit|return|"
        r"\[|\]|\{|\})"
    ),
    re.compile(r"^(?:[A-Za-z_][A-Za-z0-9_]*=\S+|.*(?:;;|\|\||&&)\s*$)"),
    # Shell option lines, including pipefail, except a real "Illegal option" error.
    re.compile(r"(?i)^(?!.*illegal option).*\bpipefail\b"),
    re.compile(r"^\s*set\s+[-+][A-Za-z]"),
)
HEADING_RE = re.compile(r"^##\s+.*?\((K-\d+)\)", re.MULTILINE)
STOPWORDS = set(
    """
    about above after again against all also am an and any are as at be because
    been before below between both but by can could did do does doing during each
    few for from further had has have having he her here hers herself him himself
    his how i if in into is it its itself just me might more most must my myself
    no nor not now of off on once only or other ought our ours ourselves out over
    own same shall she should so some such than that the their theirs them
    themselves then there these they this those through to too under until up
    very was we were what when where which while who whom why will with would you
    your yours yourself yourselves
    error errors failed failure failures fail fails failing run runs running
    workflow workflows step steps job jobs check checks checked checking action
    actions line lines file files path paths exit code command test tests
    path hash time url github com
    """.split()
)


def _utc(now):
    """Return a timezone-aware UTC time."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    return now.astimezone(dt.timezone.utc)


def _query(params):
    return urllib.parse.urlencode(sorted(params.items()))


def parse_time(value):
    """Read an ISO 8601 UTC time, or return None."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        moment = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.timezone.utc)
    return moment.astimezone(dt.timezone.utc)


def clean_log_line(line):
    """One readable log line without ANSI color codes or a timestamp prefix."""
    text = ANSI_RE.sub("", str(line or "")).replace("\ufeff", "")
    text = TIMESTAMP_PREFIX_RE.sub("", text).strip()
    text = text.replace("##[error]", "").strip()
    return " ".join(text.split())


def is_noise_line(line):
    """True when one cleaned line is echo, header, setup, teardown or blank."""
    text = clean_log_line(line)
    if not text:
        return True
    return any(pattern.search(text) for pattern in SKIP_LINE_PATTERNS)


def error_lines(log_text, limit=5):
    """Return the last few non-noise lines that show a real error."""
    lines = []
    for raw in str(log_text or "").splitlines():
        line = clean_log_line(raw)
        if not line or is_noise_line(line):
            continue
        lines.append(line)
    strong = [
        line
        for line in lines
        if ERROR_WORDS.search(line) and not GENERIC_ERROR_LINE_RE.match(line)
    ]
    generic = [line for line in lines if GENERIC_ERROR_LINE_RE.match(line)]
    hits = strong if strong else generic
    chosen = hits[-limit:] if hits else lines[-limit:]
    return chosen


def normalize_signature_text(line):
    """Strip paths, numbers, hashes, run ids and times from one error line."""
    text = clean_log_line(line).lower()
    text = URL_RE.sub("<url>", text)
    text = ISO_RE.sub("<time>", text)
    text = PATH_RE.sub("<path>", text)
    text = FILE_RE.sub("<path>", text)
    text = HEX_RE.sub("<hash>", text)
    text = NUMBER_RE.sub("<n>", text)
    text = re.sub(r"[^a-z0-9<>]+", " ", text)
    return " ".join(text.split())


def make_signature(step, error_line):
    """Return a short signature: the failing step plus the first error line."""
    clean_step = " ".join(str(step or "").split()).strip() or "(unknown step)"
    normalized = normalize_signature_text(error_line) or "no log line"
    display = "%s :: %s" % (clean_step, normalized)
    return display, display.lower()


def _extract_section(block, label):
    pattern = re.compile(
        r"(?ms)^%s(?: \(K-\d+\))?:\s*(.+?)(?=\n\s*\n|\Z)" % re.escape(label)
    )
    match = pattern.search(block)
    return match.group(1).strip() if match else ""


def extract_keywords(text):
    """Return the plain words used for a keyword match."""
    words = set()
    for word in WORD_RE.findall(str(text or "").lower()):
        if word in STOPWORDS or len(word) < 3:
            continue
        words.add(word)
    return words


def load_entries(path):
    """Read the existing K entries and their keyword sets."""
    with open(path, encoding="utf-8") as handle:
        text = handle.read().lstrip("\ufeff")
    matches = list(HEADING_RE.finditer(text))
    entries = []
    for index, match in enumerate(matches):
        start = match.start()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        block = text[start:end]
        heading = block.splitlines()[0]
        title_match = re.match(r"^##\s+.*?\s+-\s+(.+?)\s+\(K-\d+\)", heading)
        title = title_match.group(1).strip() if title_match else heading.lstrip("# ").strip()
        cause = _extract_section(block, "Cause")
        rule = _extract_section(block, "Prevention") or _extract_section(block, "Rule")
        keywords = extract_keywords("%s %s %s" % (title, cause, rule))
        entries.append(
            {
                "id": match.group(1),
                "title": title,
                "keywords": keywords,
            }
        )
    return entries


def next_entry_id(entries):
    """Return the next K number after the entries already in the file."""
    numbers = []
    for entry in entries:
        match = re.search(r"(\d+)$", entry.get("id") or "")
        if match:
            numbers.append(int(match.group(1)))
    return "K-%d" % (max(numbers) + 1 if numbers else 1)


def matching_entries(signature, entries):
    """Return every entry that matches the signature, best score first."""
    words = extract_keywords(signature)
    matches = []
    for entry in entries:
        overlap = words & set(entry.get("keywords") or ())
        if not overlap:
            continue
        if len(overlap) < 2 and not any(len(word) >= 12 for word in overlap):
            continue
        score = len(overlap) + sum(0.1 for word in overlap if len(word) >= 10)
        matches.append((score, str(entry.get("id") or ""), entry))
    matches.sort(key=lambda item: (-item[0], item[1]))
    return [entry for _score, _entry_id, entry in matches]


def match_entry(signature, entries):
    """Return the entry id when there is exactly one plain keyword match."""
    matches = matching_entries(signature, entries)
    return str(matches[0].get("id")) if len(matches) == 1 else None


def fetch_failed_runs(client, repo, start, now):
    """Return every failed run on main in the window, up to a safe page cap."""
    since = start.strftime("%Y-%m-%dT%H:%M:%SZ")
    runs = []
    page = 1
    while page <= 50:
        path = "/repos/%s/actions/runs?%s" % (
            urllib.parse.quote(str(repo).strip("/"), safe="/"),
            _query(
                {
                    "branch": BRANCH,
                    "created": ">=" + since,
                    "page": page,
                    "per_page": 100,
                    "status": "failure",
                }
            ),
        )
        data = client.get(path)
        if not isinstance(data, dict):
            raise schedule_reliability.ApiError(
                "the failed-runs response for %s is not an object" % repo
            )
        batch = data.get("workflow_runs")
        if not isinstance(batch, list):
            raise schedule_reliability.ApiError(
                "the failed-runs response for %s has no workflow_runs list" % repo
            )
        for run in batch:
            if not isinstance(run, dict):
                continue
            when = parse_time(run.get("created_at") or run.get("run_started_at"))
            if when is not None and not (start <= when <= now):
                continue
            runs.append(run)
        total = data.get("total_count")
        if len(batch) < 100:
            break
        if isinstance(total, int) and len(runs) >= total:
            break
        page += 1
    return runs


def fetch_jobs(client, repo, run_id):
    """Return the jobs of one workflow run."""
    path = "/repos/%s/actions/runs/%s/jobs?%s" % (
        urllib.parse.quote(str(repo).strip("/"), safe="/"),
        run_id,
        _query({"per_page": 100}),
    )
    data = client.get(path)
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise schedule_reliability.ApiError(
            "the jobs response for %s run %s is not a list" % (repo, run_id)
        )
    return [job for job in data["jobs"] if isinstance(job, dict)]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Return the redirect response so the caller can drop the auth header."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _checked_log_text(raw):
    if raw is None:
        raise schedule_reliability.ApiError("job log is missing (empty response)")
    if isinstance(raw, (bytes, bytearray)):
        text = raw.decode("utf-8", "replace")
    else:
        text = str(raw)
    if not text.strip():
        raise schedule_reliability.ApiError("job log is missing (empty response)")
    return text


def fetch_job_log(client, repo, job_id):
    """Return one job log as text, using the existing client and its token."""
    if hasattr(client, "get_log"):
        try:
            raw = client.get_log(repo, job_id)
        except schedule_reliability.LimitReached:
            raise
        except schedule_reliability.ApiError:
            raise
        except Exception as error:  # noqa: BLE001 - a bad log becomes a missing read
            raise schedule_reliability.ApiError(
                "cannot read job log: %s: %s" % (type(error).__name__, error)
            )
        return _checked_log_text(raw)
    path = "/repos/%s/actions/jobs/%s/logs" % (
        urllib.parse.quote(str(repo).strip("/"), safe="/"),
        job_id,
    )
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": USER_AGENT,
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = getattr(client, "token", "")
    if token:
        headers["Authorization"] = "Bearer " + token
    base = getattr(client, "base", API).rstrip("/")
    opener = getattr(client, "opener", None)
    if opener is None or opener is urllib.request.urlopen:
        opener = urllib.request.build_opener(_NoRedirect)
    open_request = opener.open if hasattr(opener, "open") else opener
    request = urllib.request.Request(base + path, headers=headers)
    try:
        try:
            with open_request(request, timeout=30) as response:
                raw = response.read()
        except urllib.error.HTTPError as error:
            location = (error.headers or {}).get("Location")
            if error.code in (301, 302, 303, 307, 308) and location:
                # GitHub redirects to a signed storage URL. Do not send the
                # GitHub token to that other host.
                redirect = urllib.request.Request(location, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(redirect, timeout=30) as response:
                    raw = response.read()
            else:
                response_headers = error.headers or {}
                body = ""
                try:
                    body = error.read().decode("utf-8", "replace")[:300]
                except Exception:  # noqa: BLE001 - the body is only for the message
                    body = ""
                remaining = str(response_headers.get("X-RateLimit-Remaining", "")).strip()
                retry = response_headers.get("Retry-After")
                rate_hit = error.code == 429 or (
                    error.code == 403
                    and (
                        remaining == "0"
                        or retry is not None
                        or "rate limit" in body.lower()
                    )
                )
                if rate_hit:
                    detail = "HTTP %d" % error.code
                    if remaining:
                        detail += ", remaining %s" % remaining
                    if retry:
                        detail += ", retry after %s" % retry
                    raise schedule_reliability.LimitReached(
                        "GitHub API rate limit reached (%s)" % detail
                    )
                raise schedule_reliability.ApiError(
                    "HTTP %d on GET %s" % (error.code, path)
                )
    except schedule_reliability.LimitReached:
        raise
    except schedule_reliability.ApiError:
        raise
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise schedule_reliability.ApiError(
            "network error: %s" % getattr(error, "reason", error)
        )
    return _checked_log_text(raw)


def failing_job(jobs):
    """Pick the first failed job, or the first job when none names a failure."""
    for job in jobs:
        if job.get("conclusion") in FAILED_CONCLUSIONS:
            return job
    for job in jobs:
        if job.get("status") == "completed" and job.get("conclusion") not in (
            None,
            "success",
            "skipped",
            "neutral",
        ):
            return job
    return jobs[0] if jobs else {}


def failing_step(job):
    """Return the first failed step name of a job."""
    steps = [step for step in (job.get("steps") or []) if isinstance(step, dict)]
    for step in steps:
        if step.get("conclusion") in FAILED_CONCLUSIONS:
            return " ".join(str(step.get("name") or "").split()) or "(unknown step)"
    for step in steps:
        if step.get("status") == "completed" and step.get("conclusion") not in (
            None,
            "success",
            "skipped",
            "neutral",
        ):
            return " ".join(str(step.get("name") or "").split()) or "(unknown step)"
    return "(unknown step)"


def collect_failure(client, repo, run):
    """Read one failed run's job, step and error log lines."""
    run_id = run.get("id")
    if run_id is None:
        raise schedule_reliability.ApiError("a failed run for %s has no id" % repo)
    jobs = fetch_jobs(client, repo, run_id)
    if not jobs:
        raise schedule_reliability.ApiError(
            "%s run %s has no jobs" % (repo, run_id)
        )
    job = failing_job(jobs)
    step = failing_step(job)
    job_id = job.get("id")
    if job_id is None:
        raise schedule_reliability.ApiError(
            "%s run %s has no failing job id" % (repo, run_id)
        )
    log_text = fetch_job_log(client, repo, job_id)
    rate_limit_line = quota_failure.quota_line(log_text)
    excerpt = error_lines(log_text)
    first_error = excerpt[0] if excerpt else "no log line"
    signature, key = make_signature(step, first_error)
    link = str(run.get("html_url") or "").strip()
    if not link:
        link = "https://github.com/%s/actions/runs/%s" % (repo, run_id)
    return {
        "repo": repo,
        "run_id": run_id,
        "link": link,
        "job": " ".join(str(job.get("name") or "(unknown job)").split()),
        "step": step,
        "error_lines": excerpt,
        "error_line": first_error,
        "signature": signature,
        "key": key,
        "quota": bool(rate_limit_line),
        "rate_limit_line": rate_limit_line,
    }


def group_failures(failures, entries):
    """Group failures by signature and mark each group known or new."""
    grouped = {}
    for failure in failures:
        key = failure["key"]
        if key not in grouped:
            grouped[key] = {
                "signature": failure["signature"],
                "key": key,
                "count": 0,
                "example_url": failure["link"],
                "job": failure["job"],
                "step": failure["step"],
                "error_lines": list(failure["error_lines"]),
                "repos": set(),
            }
        group = grouped[key]
        group["count"] += 1
        group["repos"].add(failure["repo"])
    groups = []
    for group in grouped.values():
        matches = matching_entries(group["signature"], entries)
        if len(matches) == 1:
            group["status"] = "known"
            group["entry"] = str(matches[0].get("id"))
            group["entries"] = [group["entry"]]
        elif len(matches) > 1:
            group["status"] = "ambiguous"
            group["entry"] = None
            group["entries"] = [str(entry.get("id")) for entry in matches]
        else:
            group["status"] = "new"
            group["entry"] = None
            group["entries"] = []
        group["repos"] = sorted(group["repos"])
        groups.append(group)
    new_groups = sorted(
        (group for group in groups if group["status"] == "new"),
        key=lambda group: (-group["count"], group["signature"]),
    )
    ambiguous_groups = sorted(
        (group for group in groups if group["status"] == "ambiguous"),
        key=lambda group: (-group["count"], ", ".join(group["entries"]), group["signature"]),
    )
    known_groups = sorted(
        (group for group in groups if group["status"] == "known"),
        key=lambda group: (-group["count"], group["entry"] or "", group["signature"]),
    )
    return new_groups + ambiguous_groups + known_groups


def mine(contract, client, now, entries, days=DEFAULT_DAYS):
    """Read every repo in the contract and return groups plus missing reads."""
    now = _utc(now)
    start = now - dt.timedelta(days=days)
    repos = sorted((contract.get("repos") or {}).keys())
    failures = []
    quota_failures = []
    missing = []
    rate_limited = None
    for index, repo in enumerate(repos):
        if rate_limited:
            missing.append({"repo": repo, "reason": rate_limited})
            continue
        try:
            runs = fetch_failed_runs(client, repo, start, now)
        except Exception as error:  # noqa: BLE001 - one bad repo is a missing read
            if schedule_reliability._is_rate_limit(error):
                rate_limited = str(error)
                for rest in repos[index:]:
                    missing.append({"repo": rest, "reason": rate_limited})
                break
            missing.append(
                {
                    "repo": repo,
                    "reason": "%s: %s" % (type(error).__name__, error),
                }
            )
            continue
        for run_index, run in enumerate(runs):
            try:
                failure = collect_failure(client, repo, run)
            except Exception as error:  # noqa: BLE001 - one bad run is a missing read
                if schedule_reliability._is_rate_limit(error):
                    rate_limited = str(error)
                    run_id = run.get("id")
                    missing.append(
                        {
                            "repo": repo,
                            "run_id": run_id,
                            "reason": rate_limited,
                        }
                    )
                    for rest in runs[run_index + 1:]:
                        missing.append(
                            {
                                "repo": repo,
                                "run_id": rest.get("id"),
                                "reason": rate_limited,
                            }
                        )
                    for rest in repos[index + 1:]:
                        missing.append({"repo": rest, "reason": rate_limited})
                    break
                missing.append(
                    {
                        "repo": repo,
                        "run_id": run.get("id"),
                        "reason": "%s: %s" % (type(error).__name__, error),
                    }
                )
                continue
            if failure.get("quota"):
                quota_failures.append(failure)
            else:
                failures.append(failure)
        if rate_limited:
            break
    groups = group_failures(failures, entries)
    return {
        "groups": groups,
        "failures": len(failures),
        "quota_failures": len(quota_failures),
        "missing": missing,
        "rate_limited": rate_limited,
        "next_entry_id": next_entry_id(entries),
    }


def _table_cell(value):
    return str(value or "-").replace("|", "\\|").replace("\n", " ")


def draft_entry(group, entry_id, date):
    """Return a complete draft K entry that passes knowledge_check.py."""
    signature = " ".join(str(group.get("signature") or "new cause").split())
    repos = ", ".join(group.get("repos") or []) or "unknown"
    link = group.get("example_url") or "none"
    job = group.get("job") or "unknown"
    step = group.get("step") or "unknown"
    errors = "; ".join(
        str(line).replace("`", "'").replace("\n", " ")
        for line in (group.get("error_lines") or ["(no log line)"])
    )
    return "\n".join(
        [
            "## %s - %s (%s) - %s" % (date, signature, entry_id, repos),
            "",
            "Seen: %s" % date,
            "",
            "Symptom: %s" % signature,
            "",
            "Cause (%s): not written yet; the learner grouped %d failing run(s) under this signature."
            % (entry_id, int(group.get("count") or 0)),
            "",
            "Evidence: %s; failing job `%s`; failing step `%s`; last error lines: %s"
            % (link, job, step, errors),
            "",
            "Fixed by: not fixed yet.",
            "",
            "Did not work: not recorded yet.",
            "",
            "Prevention (%s): not written yet." % entry_id,
            "",
            "Guard: manual - not reviewed yet; write a P rule and replace this line when one exists.",
            "",
            "Status: open.",
        ]
    )


def _missing_line(missing):
    if not missing:
        return ""
    parts = []
    for item in missing:
        name = str(item.get("repo") or "unknown")
        if item.get("run_id") is not None:
            name += "/run %s" % item["run_id"]
        reason = " ".join(str(item.get("reason") or "not read").split())
        parts.append("%s (%s)" % (name, reason[:160]))
    return "Missing: %s." % "; ".join(parts)


def render_report(result, date):
    """Return the monthly learned-causes report."""
    groups = result.get("groups") or []
    new_groups = [group for group in groups if group.get("status") == "new"]
    ambiguous_groups = [group for group in groups if group.get("status") == "ambiguous"]
    known_groups = [group for group in groups if group.get("status") == "known"]
    lines = [
        "# Learned causes - %s" % date,
        "",
        "Failing runs on main in the last %d days, grouped by failing step and first error line. "
        "Read %d failing run(s)." % (DEFAULT_DAYS, result.get("failures", 0)),
        "API quota failures skipped: %d." % result.get("quota_failures", 0),
        "",
        "| Status | Signature | Count | Example |",
        "| --- | --- | --- | --- |",
    ]
    for group in groups:
        if group["status"] == "known":
            status = "known %s" % group["entry"]
        elif group["status"] == "ambiguous":
            status = "ambiguous %s" % ", ".join(group.get("entries") or [])
        else:
            status = "new"
        lines.append(
            "| %s | %s | %d | %s |"
            % (
                _table_cell(status),
                _table_cell(group["signature"]),
                group["count"],
                _table_cell(group.get("example_url")),
            )
        )
    lines.extend(["", "## New causes", ""])
    if not new_groups:
        lines.append("No new causes.")
    next_id = str(result.get("next_entry_id") or "K-1")
    number_match = re.search(r"(\d+)$", next_id)
    first_number = int(number_match.group(1)) if number_match else 1
    for offset, group in enumerate(new_groups):
        entry_id = "K-%d" % (first_number + offset)
        lines.extend(
            [
                "### new: %s" % group["signature"],
                "",
                "- Count: %d" % group["count"],
                "- Example: %s" % (group.get("example_url") or "none"),
                "- Failing job: %s" % (group.get("job") or "unknown"),
                "- Failing step: %s" % (group.get("step") or "unknown"),
                "- Last error lines:",
            ]
        )
        for line in group.get("error_lines") or ["(no log line)"]:
            lines.append("  - `%s`" % str(line).replace("`", "'"))
        lines.extend(
            [
                "",
                "Draft entry (passes `scripts/knowledge_check.py`; replace the placeholder fields):",
                "",
                "```markdown",
                draft_entry(group, entry_id, date),
                "```",
                "",
            ]
        )
    lines.extend(["## Ambiguous causes", ""])
    if not ambiguous_groups:
        lines.append("No ambiguous causes.")
    for group in ambiguous_groups:
        lines.append(
            "- ambiguous %s: %s (count: %d) - example: %s"
            % (
                ", ".join(group.get("entries") or []),
                group["signature"],
                group["count"],
                group.get("example_url") or "none",
            )
        )

    lines.extend(["## Known causes", ""])
    if not known_groups:
        lines.append("No known causes.")
    for group in known_groups:
        lines.append(
            "- known %s: %s (count: %d) - example: %s"
            % (
                group["entry"],
                group["signature"],
                group["count"],
                group.get("example_url") or "none",
            )
        )
    lines.extend(
        [
            "",
            "## Next step",
            "",
            "Paste a draft entry into `%s`, replace the placeholder fields, and run "
            "`python3 scripts/knowledge_check.py`." % CAUSES_DISPLAY,
            "",
            "Write `Guard: Pn` when a checker rule guards it. Otherwise keep "
            "`Guard: manual - <one-line reason>` and run "
            "`python3 scripts/knowledge_check.py --write-report`.",
            "",
            "The learner never edits `%s` by itself." % CAUSES_DISPLAY,
        ]
    )
    if result.get("rate_limited"):
        lines.extend(["", "Rate limit hit: %s." % result["rate_limited"]])
    missing = _missing_line(result.get("missing") or [])
    if missing:
        lines.extend(["", missing])
    return "\n".join(lines).rstrip() + "\n"


def load_contract(path):
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    repos = data.get("repos") if isinstance(data, dict) else None
    if not isinstance(repos, dict) or not repos:
        raise ValueError("%s has no repos object with at least one repository." % path)
    return data


def write_text(path, text):
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def main(argv=None, client=None, now=None):
    parser = argparse.ArgumentParser(description="Learn repeated failure causes from main.")
    parser.add_argument("--contract", default=DEFAULT_CONTRACT)
    parser.add_argument("--causes", default=DEFAULT_CAUSES)
    parser.add_argument("--out-dir", default=DEFAULT_OUT_DIR)
    parser.add_argument("--summary", default=os.environ.get("GITHUB_STEP_SUMMARY", ""))
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS)
    parser.add_argument("--now", default=None, help="UTC time for tests, ISO 8601")
    args = parser.parse_args(argv)

    now = now or parse_time(args.now) or dt.datetime.now(dt.timezone.utc)
    now = _utc(now)
    try:
        contract = load_contract(args.contract)
    except (OSError, ValueError, UnicodeError) as error:
        print("::error title=Learned causes not written::%s" % error, file=sys.stderr)
        return 1
    try:
        entries = load_entries(args.causes)
    except (OSError, UnicodeError) as error:
        print("::error title=Learned causes not written::%s" % error, file=sys.stderr)
        return 1

    if client is None:
        token = (
            os.environ.get(TOKEN_ENV, "").strip()
            or os.environ.get("GITHUB_TOKEN", "").strip()
        )
        client = schedule_reliability.Client(token)

    result = mine(contract, client, now, entries, days=args.days)
    markdown = render_report(result, now.strftime("%Y-%m-%d"))
    report_path = os.path.join(args.out_dir, now.strftime("%Y-%m-%d") + ".md")
    causes_real = os.path.realpath(os.path.abspath(args.causes))
    if os.path.realpath(os.path.abspath(report_path)) == causes_real:
        print(
            "::error title=Learned causes not written::refusing to write the report over the knowledge file: %s"
            % args.causes,
            file=sys.stderr,
        )
        return 1
    if args.summary and os.path.realpath(os.path.abspath(args.summary)) == causes_real:
        print(
            "::error title=Learned causes not written::refusing to write the summary over the knowledge file: %s"
            % args.causes,
            file=sys.stderr,
        )
        return 1
    try:
        write_text(report_path, markdown)
    except OSError as error:
        print("::error title=Learned causes not written::%s" % error, file=sys.stderr)
        return 1
    print(markdown)
    if args.summary:
        try:
            with open(args.summary, "a", encoding="utf-8") as handle:
                handle.write(markdown)
        except OSError as error:
            print("::warning::Could not write the step summary: %s" % error, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
