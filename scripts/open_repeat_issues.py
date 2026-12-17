#!/usr/bin/env python3
"""Open one issue for every workflow that failed on main twice in the last week.

The script reads the same repository contract and failed-run data as
`ecosystem_report.py`. For each workflow with 2 or more failed runs on main in
the last 7 days it opens one issue in the repository where the workflow lives,
unless an open issue with the same title already exists or this workflow
already had an issue this week.

The issue body states the failure count, the newest and oldest failing run
links with short commit SHAs, the last ten lines of the newest failing job
log, and the closest K entry from `plans/knowledge/ci-causes.md` when one
matches by workflow name or by a repeated word in the log. Labels are used only
when they already exist in that repository and a missing label is named in the
body. It never creates a label, reopens a closed issue, or comments on an
issue.

Failed runs whose failure line is only a GitHub API rate-limit message are
skipped as quota with one plain line and do not count toward a repeat failure.
A repository that cannot be read is skipped with one plain line. The command
exits 0 unless it cannot write its own log file.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import io
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile

import ecosystem_report
import quota_failure

API = ecosystem_report.API
BRANCH = ecosystem_report.BRANCH
MIN_FAILURES = 2
WINDOW_DAYS = 7
TITLE_FORMAT = "Repeat failure: %s on main"
DESIRED_LABELS = ("bug", "ci")
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONTRACT = os.path.join(HERE, "..", "contract", "contract.json")
DEFAULT_CAUSES = os.path.join(HERE, "..", "plans", "knowledge", "ci-causes.md")
DEFAULT_LOG = os.path.join("reports", "repeat-issues.log")
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
WORD = re.compile(r"[A-Za-z][A-Za-z0-9_'-]{2,}")
K_HEADING = re.compile(r"^(\d{4}-\d{2}-\d{2})\s+-\s+(.*?)\s*\(K-(\d+)\)(.*)$")
WORD_STOP = {
    "about", "above", "after", "again", "against", "all", "also", "and",
    "any", "are", "because", "been", "before", "being", "below", "between",
    "both", "but", "can", "cannot", "could", "did", "does", "doing", "done",
    "down", "during", "each", "error", "errors", "even", "every", "failed",
    "failure", "from", "further", "github", "had", "has", "have", "here",
    "into", "its", "itself", "job", "jobs", "just", "line", "lines", "made",
    "make", "more", "most", "must", "not", "now", "off", "once", "one",
    "only", "other", "our", "out", "over", "own", "process", "run", "runner",
    "running", "runs", "same", "should", "some", "step", "steps", "such",
    "test", "tests", "than", "that", "the", "their", "them", "then", "there",
    "these", "they", "this", "those", "through", "too", "true", "false",
    "under", "ubuntu", "use", "used", "using", "very", "was", "were", "what",
    "when", "where", "which", "while", "who", "will", "with", "workflow",
    "workflows", "would", "your", "exit", "code", "command", "completed",
    "checkout", "shell", "bash", "latest", "version", "commit", "branch",
    "main", "action", "actions", "null", "none",
}


def query(params):
    """Build a deterministic query string."""
    return urllib.parse.urlencode(sorted(params.items()))


class Client(ecosystem_report.Client):
    """GitHub API client with POST and raw log download."""

    def request(self, method, path, payload=None, raw=False):
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "kingvacua-repeat-issues",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            self.base + path, data=data, headers=headers, method=method
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body = response.read()
        except urllib.error.HTTPError as error:
            if error.code == 404:
                raise ecosystem_report.NotFound(
                    "HTTP 404 on %s %s" % (method, path)
                ) from error
            raise ecosystem_report.ApiError(
                "HTTP %d on %s %s" % (error.code, method, path)
            ) from error
        except Exception as error:  # noqa: BLE001 - one step failure is a plain line
            raise ecosystem_report.ApiError(
                "%s: %s" % (type(error).__name__, error)
            ) from error
        if raw:
            return body
        try:
            return json.loads(body) if body else {}
        except ValueError as error:
            raise ecosystem_report.ApiError(
                "invalid JSON response on %s %s" % (method, path)
            ) from error

    def post(self, path, payload):
        """Create one issue and return the API response."""
        return self.request("POST", path, payload=payload)

    def download(self, path):
        """Download a job log and return its bytes, following a redirect."""
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "kingvacua-repeat-issues",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        url = self.base + path
        request = urllib.request.Request(url, headers=headers, method="GET")
        opener = urllib.request.build_opener(_NoRedirect())
        try:
            with opener.open(request, timeout=30) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            if error.code in (301, 302, 303, 307, 308):
                location = error.headers.get("Location")
                if not location:
                    raise ecosystem_report.ApiError(
                        "HTTP %d on GET %s has no Location header" % (error.code, path)
                    ) from error
                location = urllib.parse.urljoin(url, location)
                try:
                    with urllib.request.urlopen(location, timeout=60) as response:
                        return response.read()
                except Exception as redirect_error:  # noqa: BLE001
                    raise ecosystem_report.ApiError(
                        "job log download failed: %s"
                        % ecosystem_report.reason_text(redirect_error)
                    ) from redirect_error
            if error.code == 404:
                raise ecosystem_report.NotFound("HTTP 404 on GET %s" % path) from error
            raise ecosystem_report.ApiError(
                "HTTP %d on GET %s" % (error.code, path)
            ) from error
        except Exception as error:  # noqa: BLE001
            raise ecosystem_report.ApiError(
                "%s: %s" % (type(error).__name__, error)
            ) from error


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Let the caller follow a log redirect without sending the token again."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def reason(error):
    """One short plain reason line."""
    return ecosystem_report.reason_text(error)


def load_causes(path):
    """Read the K entries from ci-causes.md."""
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    entries = []
    for section in re.split(r"(?m)^##\s+", text)[1:]:
        heading, _, body = section.partition("\n")
        heading = heading.strip()
        match = K_HEADING.match(heading)
        if not match:
            continue
        title = match.group(2).strip()
        text_lower = heading.lower() + "\n" + body.lower()
        entries.append(
            {
                "id": "K-%s" % match.group(3),
                "number": int(match.group(3)),
                "title": title,
                "text": text_lower,
            }
        )
    return entries


def repeated_words(text):
    """Words that appear at least twice in the log, with their counts."""
    counts = collections.Counter()
    for token in WORD.findall((text or "").lower()):
        token = token.strip("'-'")
        if len(token) < 4 or token in WORD_STOP:
            continue
        counts[token] += 1
    return {word: count for word, count in counts.items() if count >= 2}


def has_word(text, word):
    """True when `word` appears as a whole lower-case word in `text`."""
    pattern = r"(?<![a-z0-9_])" + re.escape(word) + r"(?![a-z0-9_])"
    return re.search(pattern, text) is not None


def has_phrase(text, phrase):
    """True when a workflow name or file name appears as a whole phrase."""
    pattern = r"(?<![a-z0-9_])" + re.escape(phrase) + r"(?![a-z0-9_])"
    return re.search(pattern, text) is not None


def closest_cause(entries, workflow, workflow_path, log_text):
    """Return (entry, matched_by) for the closest K entry, or (None, None)."""
    terms = []
    if workflow and workflow != "unknown":
        terms.append(workflow.lower())
    elif workflow_path:
        basename = os.path.basename(str(workflow_path)).lower()
        if basename:
            terms.append(basename)
        stem = os.path.splitext(basename)[0]
        if stem and stem not in terms:
            terms.append(stem)
    repeated = repeated_words(log_text)
    best = None
    for entry in entries:
        text = entry["text"]
        name_hit = False
        hit_term = None
        for term in terms:
            if term and has_phrase(text, term):
                name_hit = True
                hit_term = term
                break
        matched_words = sorted(word for word in repeated if has_word(text, word))
        if not name_hit and not matched_words:
            continue
        score = (
            1 if name_hit else 0,
            len(matched_words),
            sum(repeated[word] for word in matched_words),
            entry["number"],
        )
        if best is None or score > best[0]:
            best = (score, entry, name_hit, hit_term, matched_words)
    if best is None:
        return None, None
    _score, entry, name_hit, _hit_term, matched_words = best
    if name_hit and matched_words:
        reason_text = "workflow name and repeated log word: %s" % matched_words[0]
    elif name_hit:
        reason_text = "workflow name"
    else:
        reason_text = "repeated log word: %s" % ", ".join(matched_words[:3])
    return entry, reason_text


def decode_log(raw):
    """Decode a job log, including a ZIP archive when GitHub returns one."""
    if isinstance(raw, str):
        return raw
    data = raw or b""
    if data[:2] == b"PK":
        pieces = []
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                for name in sorted(archive.namelist()):
                    if name.endswith("/"):
                        continue
                    try:
                        pieces.append(archive.read(name).decode("utf-8", "replace"))
                    except Exception:  # noqa: BLE001 - skip an unreadable archive member
                        continue
        except Exception as error:  # noqa: BLE001
            raise ecosystem_report.ApiError(
                "job log archive could not be read: %s" % reason(error)
            ) from error
        return "\n".join(pieces)
    return data.decode("utf-8", "replace")


def last_ten_lines(text):
    """Return the last ten non-trailing-empty lines of text."""
    cleaned = ANSI.sub("", text or "")
    lines = cleaned.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    while lines and lines[-1] == "":
        lines.pop()
    return lines[-10:]


def find_failing_job(client, repo, run):
    """Return (job, error_text) for the newest failing job in one run."""
    run_id = run.get("id")
    if not run_id:
        return None, "the newest failing run has no run id"
    data = client.get(
        "/repos/%s/actions/runs/%s/jobs?%s"
        % (repo, run_id, query({"filter": "latest", "per_page": 100}))
    )
    jobs = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(jobs, list):
        return None, "the jobs response has no jobs list"
    candidates = [
        job
        for job in jobs
        if isinstance(job, dict)
        and str(job.get("conclusion") or "").lower()
        in ("failure", "timed_out", "startup_failure")
    ]
    if not candidates:
        candidates = [
            job
            for job in jobs
            if isinstance(job, dict)
            and str(job.get("conclusion") or "").lower()
            not in ("success", "skipped", "neutral", "cancelled")
        ]
    if not candidates:
        candidates = [job for job in jobs if isinstance(job, dict)]
    if not candidates:
        return None, "no job found in the newest failing run"

    def when(job):
        moment = ecosystem_report.parse_time(
            job.get("completed_at") or job.get("started_at") or ""
        )
        return moment.timestamp() if moment else 0.0

    return max(candidates, key=lambda job: (when(job), job.get("id") or 0)), None


def newest_log(client, repo, run):
    """Return (full_text, last_ten_lines, error_text)."""
    try:
        job, error_text = find_failing_job(client, repo, run)
    except Exception as error:  # noqa: BLE001
        return None, [], reason(error)
    if job is None:
        return None, [], error_text
    job_id = job.get("id")
    if not job_id:
        return None, [], "the failing job has no job id"
    try:
        raw = client.download("/repos/%s/actions/jobs/%s/logs" % (repo, job_id))
    except Exception as error:  # noqa: BLE001
        return None, [], reason(error)
    try:
        text = decode_log(raw)
    except Exception as error:  # noqa: BLE001
        return None, [], reason(error)
    return text, last_ten_lines(text), None


def list_issues(client, repo):
    """Return all issues in a repository, without pull requests."""
    issues = []
    page = 1
    while page <= 20:
        data = client.get(
            "/repos/%s/issues?%s"
            % (
                repo,
                query(
                    {
                        "direction": "desc",
                        "page": page,
                        "per_page": 100,
                        "sort": "created",
                        "state": "all",
                    }
                ),
            )
        )
        if not isinstance(data, list):
            raise ecosystem_report.ApiError(
                "the issues response for %s is not a list" % repo
            )
        issues.extend(
            item
            for item in data
            if isinstance(item, dict) and "pull_request" not in item
        )
        if len(data) < 100:
            break
        page += 1
    return issues


def list_labels(client, repo):
    """Return the existing label names in a repository."""
    labels = []
    page = 1
    while page <= 20:
        data = client.get(
            "/repos/%s/labels?%s"
            % (repo, query({"page": page, "per_page": 100}))
        )
        if not isinstance(data, list):
            raise ecosystem_report.ApiError(
                "the labels response for %s is not a list" % repo
            )
        for item in data:
            if isinstance(item, dict) and item.get("name"):
                labels.append(str(item["name"]))
        if len(data) < 100:
            break
        page += 1
    return labels


def split_quota_runs(client, repo, runs):
    """Split failed runs into real failures and API quota failures."""
    real = []
    quota = []
    for run in runs:
        is_quota, _line = quota_failure.classify_run(client, repo, run)
        if is_quota:
            quota.append(run)
        else:
            real.append(run)
    return real, quota


def group_failed_runs(runs):
    """Group failed runs by workflow name."""
    groups = collections.defaultdict(list)
    for run in runs:
        name = str(run.get("name") or run.get("path") or "unknown")
        groups[name].append(run)
    return groups


def run_when(run):
    """Timestamp for ordering runs, or the epoch when missing."""
    moment = ecosystem_report.parse_time(
        run.get("created_at") or run.get("run_started_at") or ""
    )
    return moment.timestamp() if moment else 0.0


def run_link(repo, run):
    """The link to one workflow run."""
    link = str(run.get("html_url") or "").strip()
    if link:
        return link
    if run.get("id"):
        return "https://github.com/%s/actions/runs/%s" % (repo, run.get("id"))
    return "(no link)"


def short_sha(run):
    """The short commit SHA for one run."""
    sha = str(run.get("head_sha") or "").strip()
    return sha[:7] if sha else "unknown"


def run_time(run):
    """A short readable time for one run."""
    return ecosystem_report.format_time(
        run.get("created_at") or run.get("run_started_at") or ""
    )


def existing_issue(issues, title, now):
    """Return (open_issue, recent_closed_issue) for a title."""
    matches = [issue for issue in issues if str(issue.get("title") or "") == title]
    open_issue = next(
        (issue for issue in matches if str(issue.get("state") or "").lower() == "open"),
        None,
    )
    if open_issue is not None:
        return open_issue, None
    for issue in matches:
        when = ecosystem_report.parse_time(
            issue.get("closed_at") or issue.get("created_at") or ""
        )
        if when is None or now - when <= dt.timedelta(days=WINDOW_DAYS):
            return None, issue
    return None, None


def render_body(
    repo,
    workflow,
    runs,
    newest,
    oldest,
    full_log,
    log_lines,
    log_error,
    cause,
    matched_by,
    labels_added,
    labels_missing,
):
    """Build one issue body in plain words."""
    lines = [
        "# %s" % (TITLE_FORMAT % workflow),
        "",
        "Workflow `%s` failed on main %d times in the last 7 days." % (
            workflow,
            len(runs),
        ),
        "",
        "- Newest failing run: %s (commit `%s`, %s)."
        % (run_link(repo, newest), short_sha(newest), run_time(newest)),
        "- Oldest failing run: %s (commit `%s`, %s)."
        % (run_link(repo, oldest), short_sha(oldest), run_time(oldest)),
        "",
    ]
    if cause:
        lines.append(
            "Closest known cause: %s - %s (matched by %s)."
            % (cause["id"], cause["title"], matched_by)
        )
    else:
        lines.append(
            "No known cause in ci-causes.md matches this failure. "
            "Add the cause to ci-causes.md as a new K entry."
        )
    lines += ["", "Last 10 lines of the newest failing job log:", ""]
    if log_lines:
        lines.append("```text")
        lines.extend(log_lines)
        lines.append("```")
    elif log_error:
        lines.append("Could not read the newest failing job log: %s" % log_error)
    else:
        lines.append("The newest failing job log was empty.")
    lines.append("")
    if labels_added:
        lines.append("Labels added: %s." % ", ".join(labels_added))
    else:
        lines.append("Labels added: none.")
    if labels_missing:
        lines.append(
            "Labels skipped because they do not exist in this repo: %s."
            % ", ".join(labels_missing)
        )
    return "\n".join(lines) + "\n"


def write_log(lines, path):
    """Write the plain log file. Raise OSError when it cannot be written."""
    folder = os.path.dirname(os.path.abspath(path))
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + ("\n" if lines else ""))


def main(argv=None, client=None, now=None):
    parser = argparse.ArgumentParser(
        description="Open issues for workflows that failed twice in the last week."
    )
    parser.add_argument("--contract", default=DEFAULT_CONTRACT)
    parser.add_argument("--causes", default=DEFAULT_CAUSES)
    parser.add_argument("--log", default=DEFAULT_LOG)
    args = parser.parse_args(argv)

    now = now or dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    now = now.astimezone(dt.timezone.utc)

    log_lines = []

    def note(line):
        log_lines.append(line)

    try:
        contract = ecosystem_report.load_contract(args.contract)
    except (OSError, ValueError) as error:
        note("Could not read the contract: %s" % reason(error))
        contract = None
    try:
        causes = load_causes(args.causes)
    except OSError as error:
        note("Could not read ci-causes.md: %s" % reason(error))
        causes = []

    if client is None:
        token = os.environ.get("GH_TOKEN", "").strip() or os.environ.get(
            "GITHUB_TOKEN", ""
        ).strip()
        client = Client(token)

    if contract is not None:
        for repo in sorted(contract.get("repos") or {}):
            try:
                runs = ecosystem_report.failed_runs(client, repo, now)
            except Exception as error:  # noqa: BLE001 - skip one unreadable repo
                note("Skipped %s: %s" % (repo, reason(error)))
                continue
            real_runs, quota_runs = split_quota_runs(client, repo, runs)
            for run in quota_runs:
                note(
                    quota_failure.quota_skip_line(
                        "%s %s run %s"
                        % (
                            repo,
                            str(run.get("name") or run.get("path") or "unknown"),
                            run.get("id"),
                        )
                    )
                )
            groups = group_failed_runs(real_runs)
            eligible = [
                (workflow, group)
                for workflow, group in sorted(groups.items())
                if len(group) >= MIN_FAILURES
            ]
            if not eligible:
                note(
                    "Checked %s: no workflow failed 2 or more times in the last 7 days."
                    % repo
                )
                continue
            try:
                issues = list_issues(client, repo)
                all_labels = list_labels(client, repo)
            except Exception as error:  # noqa: BLE001 - skip this repo with a line
                note("Skipped %s: %s" % (repo, reason(error)))
                continue
            label_lookup = {name.lower(): name for name in all_labels}
            labels_added = [
                label_lookup[desired.lower()]
                for desired in DESIRED_LABELS
                if desired.lower() in label_lookup
            ]
            labels_missing = [
                desired
                for desired in DESIRED_LABELS
                if desired.lower() not in label_lookup
            ]
            for workflow, group in eligible:
                title = TITLE_FORMAT % workflow
                open_issue, recent_closed = existing_issue(issues, title, now)
                if open_issue is not None:
                    note(
                        "Skipped %s %s: open issue #%s already exists."
                        % (repo, workflow, open_issue.get("number", "?"))
                    )
                    continue
                if recent_closed is not None:
                    note(
                        "Skipped %s %s: closed issue #%s is from this week; not reopened."
                        % (repo, workflow, recent_closed.get("number", "?"))
                    )
                    continue
                ordered = sorted(group, key=run_when, reverse=True)
                newest, oldest = ordered[0], ordered[-1]
                full_log, log_lines, log_error = newest_log(client, repo, newest)
                cause, matched_by = closest_cause(
                    causes,
                    workflow,
                    newest.get("path") or "",
                    full_log or "",
                )
                body = render_body(
                    repo,
                    workflow,
                    group,
                    newest,
                    oldest,
                    full_log,
                    log_lines,
                    log_error,
                    cause,
                    matched_by,
                    labels_added,
                    labels_missing,
                )
                try:
                    created = client.post(
                        "/repos/%s/issues" % repo,
                        {"title": title, "body": body, "labels": labels_added},
                    )
                except Exception as error:  # noqa: BLE001 - log and keep going
                    note(
                        "Skipped %s %s: could not open issue: %s"
                        % (repo, workflow, reason(error))
                    )
                    continue
                number = created.get("number") if isinstance(created, dict) else None
                url = created.get("html_url") if isinstance(created, dict) else ""
                label = "#%s" % number if number else "an issue"
                note(
                    "Opened %s for %s %s%s"
                    % (label, repo, workflow, (": " + url) if url else ".")
                )

    try:
        write_log(log_lines, args.log)
    except OSError as error:
        print(
            "::error title=Repeat issue log not written::%s" % reason(error),
            file=sys.stderr,
        )
        return 1
    for line in log_lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
