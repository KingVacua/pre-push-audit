#!/usr/bin/env python3
"""Heal missed scheduled workflows in this repository only (rule P62).

GitHub's scheduler is best effort: under high load it can delay or drop a
scheduled run with no failed or cancelled run in the history. This script
reads the local schedule map, checks the newest completed main run for each
scheduled workflow, and dispatches a workflow only when its last completed
run is older than its expected cron gap.

Safety rules:
- only KingVacua/pre-push-audit is owned; any other repository is refused;
- the healer workflow itself is never dispatched;
- the same workflow is never dispatched twice inside one hour, using the
  shared status/heal.json cooldown key;
- --dry-run prints what it would do and writes no state, dispatch or issue;
- one plain summary issue in this repository is updated in place when a
  dispatch is made;
- the built-in GITHUB_TOKEN is used; no new secret is needed.

The existing scripts/heal_missed_schedules.py is a canonical shared file
copied to seven repositories. This file is separate so this repository's
stricter healer does not require edits in another repository.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import ast
import datetime as dt
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import check_schedule_freshness  # noqa: E402
import schedule_health  # noqa: E402
import schedule_map  # noqa: E402
import workflow_text  # noqa: E402

RULE = "P62"
OWNED_REPO = "KingVacua/pre-push-audit"
WORKFLOW_DIR = ".github/workflows"
SELF_WORKFLOW = ".github/workflows/heal-schedules.yml"
SCRIPT_REL = "scripts/heal_own_schedules.py"
TEST_REL = "tests/test_heal_own_schedules.py"
DEFAULT_STATE = "status/heal.json"
ISSUE_TITLE = "Missed schedule healing"
ISSUE_MARKER = "<!-- schedule-heal-summary -->"
DEFAULT_COOLDOWN_MINUTES = 60
MAX_COOLDOWN_MINUTES = 7 * 24 * 60
MAX_STATE_ENTRIES = 400
MAX_INPUT_BYTES = 1024 * 1024
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
API = "https://api.github.com"
TOKEN_ENV_NAMES = ("GITHUB_TOKEN", "GH_TOKEN")
USER_AGENT = "kingvacua-schedule-healer"
MIN_TIME = dt.datetime(2000, 1, 1, tzinfo=dt.timezone.utc)
REQUIRED_TESTS = (
    "test_heals_one_missed_job",
    "test_skips_job_inside_gap",
    "test_refuses_second_dispatch_inside_hour",
    "test_refuses_repo_it_does_not_own",
)


class OwnershipError(ValueError):
    """The script was pointed at a repository it does not own."""


class LimitReached(RuntimeError):
    """The GitHub API rate limit was reached."""


class ApiError(RuntimeError):
    """A GitHub API call failed or returned an unusable response."""


class PlainArgumentParser(argparse.ArgumentParser):
    """Argument parser whose errors become one plain line."""

    def error(self, message):
        raise ValueError(" ".join(str(message).split())[:240])


def _short(value, limit=240):
    text = " ".join(str("" if value is None else value).split())
    if len(text) > limit:
        text = text[: max(0, limit - 3)].rstrip() + "..."
    return text


def _inside(root, path):
    try:
        return os.path.commonpath(
            [os.path.realpath(root), os.path.realpath(path)]
        ) == os.path.realpath(root)
    except ValueError:
        return False


def _parse_time(value, now=None):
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
    moment = moment.astimezone(dt.timezone.utc)
    if moment < MIN_TIME:
        return None
    if now is not None and moment > now + dt.timedelta(minutes=1):
        return None
    return moment


def _stamp(now):
    return now.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _duration(minutes):
    total = int(round(float(minutes)))
    if total < 60:
        return "%dm" % total
    hours, mins = divmod(total, 60)
    if hours < 24:
        return "%dh %dm" % (hours, mins) if mins else "%dh" % hours
    days, hours = divmod(hours, 24)
    return "%dd %dh" % (days, hours) if hours else "%dd" % days


def check_owned_repo(repo):
    """Return the owned repository name, or raise OwnershipError."""
    cleaned = str(repo or "").strip().strip("/")
    if cleaned != OWNED_REPO:
        raise OwnershipError(
            "refusing repository %s: this healer only dispatches workflows in %s"
            % (cleaned or "(empty)", OWNED_REPO)
        )
    return OWNED_REPO


# --- state -----------------------------------------------------------------


def load_state(path, root=None, now=None):
    state = {"reruns": {}, "dispatches": {}}
    path = os.path.abspath(path)
    if root is not None and not _inside(root, path):
        raise ValueError("%s: resolves outside the repository" % path)
    if not os.path.lexists(path):
        return state
    if not os.path.isfile(path):
        raise ValueError("%s: is not a regular file" % path)
    if os.path.getsize(path) > MAX_INPUT_BYTES:
        raise ValueError("%s: is larger than the size limit" % path)
    try:
        with open(path, encoding="utf-8") as handle:
            loaded = json.load(handle)
    except (OSError, ValueError) as error:
        raise ValueError("%s: cannot read state (%s)" % (path, _short(error)))
    if not isinstance(loaded, dict):
        raise ValueError("%s: state must be a JSON object" % path)
    unknown = sorted(set(loaded) - {"reruns", "dispatches"})
    if unknown:
        raise ValueError("%s: unknown state field %s" % (path, unknown[0]))
    now = now or dt.datetime.now(dt.timezone.utc)
    for key in ("reruns", "dispatches"):
        value = loaded.get(key)
        if not isinstance(value, dict):
            raise ValueError("%s: field %s must be an object" % (path, key))
        clean = {}
        for entry_key, stamp in value.items():
            if (
                not isinstance(entry_key, str)
                or not entry_key.strip()
                or len(entry_key) > 500
            ):
                raise ValueError("%s: unreadable state key in %s" % (path, key))
            if _parse_time(stamp, now) is None:
                raise ValueError(
                    "%s: unreadable or future timestamp for %s"
                    % (path, _short(entry_key, 60))
                )
            clean[entry_key] = stamp.strip()
        state[key] = clean
    return state


def save_state(path, state, root=None):
    path = os.path.abspath(path)
    if root is not None and not _inside(root, path):
        raise ValueError("%s: resolves outside the repository" % path)
    text = json.dumps(state, indent=2, sort_keys=True) + "\n"
    folder = os.path.dirname(path)
    try:
        os.makedirs(folder, exist_ok=True)
        fd, temp_path = tempfile.mkstemp(prefix=".tmp-", dir=folder)
    except OSError as error:
        raise ValueError("%s: cannot write state (%s)" % (path, error))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(temp_path, path)
    except Exception:
        try:
            os.unlink(temp_path)
        except OSError:
            pass
        raise


def trim_state(state):
    items = sorted(
        state.get("dispatches", {}).items(), key=lambda pair: str(pair[1])
    )
    state["dispatches"] = dict(items[-MAX_STATE_ENTRIES:])
    return state


def on_cooldown(state, key, now, cooldown_minutes):
    last = _parse_time(state.get("dispatches", {}).get(key))
    if last is None:
        return False
    return (now - last).total_seconds() < cooldown_minutes * 60


def dispatch_key(repo, rel):
    # Same shape as the shared self-check healer, so both obey one cooldown.
    return "heal|%s|%s" % (repo, rel)


# --- API client ------------------------------------------------------------


class Client:
    """Small GitHub API client; the token travels only in a header."""

    def __init__(self, token, base=API, opener=urllib.request.urlopen, timeout=30):
        self.token = (token or "").strip()
        self.base = base.rstrip("/")
        self.opener = opener
        self.timeout = timeout

    def request(self, method, path, data=None):
        body = None if data is None else json.dumps(data).encode("utf-8")
        headers = {
            "Authorization": "Bearer " + self.token,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": USER_AGENT,
        }
        if body is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            self.base + path, data=body, method=method, headers=headers
        )
        try:
            with self.opener(request, timeout=self.timeout) as response:
                raw = response.read()
                if len(raw) > MAX_RESPONSE_BYTES:
                    raise ApiError("response is larger than the size limit")
        except urllib.error.HTTPError as error:
            response_headers = error.headers or {}
            remaining = str(
                response_headers.get("X-RateLimit-Remaining", "")
            ).strip()
            retry = response_headers.get("Retry-After")
            text = ""
            try:
                text = error.read().decode("utf-8", "replace")[:300]
            except Exception:  # noqa: BLE001 - error body is only for the message
                text = ""
            rate_hit = error.code == 429 or (
                error.code == 403
                and (
                    remaining == "0"
                    or retry is not None
                    or "rate limit" in text.lower()
                )
            )
            if rate_hit:
                raise LimitReached("GitHub API rate limit reached (HTTP %d)" % error.code)
            message = "HTTP %d %s" % (error.code, getattr(error, "reason", "") or "")
            if text.strip():
                message += ": " + " ".join(text.split())[:160]
            raise ApiError(message.strip())
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise ApiError(
                "network error: %s" % getattr(error, "reason", error)
            )
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as error:
            raise ApiError("invalid JSON response: %s" % _short(error, 120))

    def get(self, path):
        return self.request("GET", path)

    def post(self, path, data=None):
        return self.request("POST", path, data or {})

    def patch(self, path, data=None):
        return self.request("PATCH", path, data or {})


# --- schedule map and workflow discovery -----------------------------------


def _supports_dispatch(path):
    try:
        with open(path, encoding="utf-8") as handle:
            doc = workflow_text.load_yaml(handle.read())
    except Exception:  # noqa: BLE001 - unreadable workflow is skipped plainly
        return None
    triggers = doc.data.get("on") if isinstance(doc.data, dict) else None
    if isinstance(triggers, dict):
        return "workflow_dispatch" in triggers
    if isinstance(triggers, list):
        return "workflow_dispatch" in triggers
    if isinstance(triggers, str):
        return triggers == "workflow_dispatch"
    return False


def discover_workflows(root, repo, now):
    """Read the schedule map and return (workflows, map_summary, errors)."""
    mapped = schedule_map.scan_local_repo(root, repo)
    summary = {
        "files": int(mapped.get("workflows") or 0),
        "clashes": len(mapped.get("clashes") or []),
        "parse_errors": len(mapped.get("parse_errors") or []),
    }
    errors = []
    seen = set()
    for error in mapped.get("parse_errors") or []:
        rel = str(error.get("file") or "")
        seen.add(rel)
        errors.append("%s: %s" % (rel, error.get("message") or "cannot parse"))
    workflows = []
    for item in check_schedule_freshness.scheduled_workflows(root):
        rel = str(item.get("rel") or "")
        if item.get("parse_error"):
            if rel not in seen:
                errors.append(
                    "%s: cannot parse workflow: %s" % (rel, item["parse_error"])
                )
            continue
        crons = [str(cron) for cron in item.get("crons") or [] if str(cron).strip()]
        if not crons:
            continue
        gaps = []
        bad = None
        for cron in crons:
            try:
                gap = schedule_health.expected_gap_minutes(cron, now)
            except Exception as error:  # noqa: BLE001 - unreadable cron is skipped
                bad = "cron %r: %s" % (cron, _short(error, 120))
                break
            if gap > 0:
                gaps.append(int(gap))
        if bad or not gaps:
            errors.append("%s: %s" % (rel, bad or "no expected gap from cron"))
            continue
        path = os.path.join(root, *rel.split("/"))
        workflows.append(
            {
                "file": os.path.basename(rel),
                "rel": rel,
                "name": str(item.get("name") or os.path.basename(rel)),
                "crons": crons,
                "gap_minutes": min(gaps),
                "dispatchable": _supports_dispatch(path),
            }
        )
    workflows.sort(key=lambda row: row["rel"])
    return workflows, summary, errors


def newest_run_time(payload, now):
    """Return the newest completed run time from a runs response, or None."""
    if not isinstance(payload, dict) or not isinstance(
        payload.get("workflow_runs"), list
    ):
        raise ApiError("response has no workflow_runs list")
    newest = None
    for run in payload["workflow_runs"]:
        if not isinstance(run, dict):
            continue
        status = run.get("status")
        if status is not None and str(status).strip() not in ("", "completed"):
            continue
        moment = None
        for field in ("created_at", "run_started_at", "updated_at"):
            value = run.get(field)
            if value not in (None, ""):
                moment = _parse_time(value, now)
                if moment is not None:
                    break
        if moment is not None and (newest is None or moment > newest):
            newest = moment
    return newest


# --- summary issue ---------------------------------------------------------


def list_issues(client):
    issues = []
    for page in range(1, 6):
        data = client.get(
            "/repos/%s/issues?state=all&per_page=100&sort=created&direction=desc&page=%d"
            % (OWNED_REPO, page)
        )
        if not isinstance(data, list):
            raise ApiError("issues response is not a list")
        issues.extend(
            item
            for item in data
            if isinstance(item, dict) and "pull_request" not in item
        )
        if len(data) < 100:
            break
    return issues


def find_summary_issue(client):
    matches = []
    for issue in list_issues(client):
        title = str(issue.get("title") or "")
        body = str(issue.get("body") or "")
        if title == ISSUE_TITLE or ISSUE_MARKER in body:
            matches.append(issue)
    if not matches:
        return None
    opened = [
        item
        for item in matches
        if str(item.get("state") or "").lower() == "open"
    ]
    pool = opened or matches

    def _number(issue):
        try:
            return int(issue.get("number"))
        except (TypeError, ValueError):
            return 10 ** 18

    return sorted(pool, key=_number)[0]


def render_summary(healed, now):
    lines = [
        ISSUE_MARKER,
        "# %s" % ISSUE_TITLE,
        "",
        "Last heal on %s (UTC) in `%s`." % (_stamp(now), OWNED_REPO),
        "",
        "| Workflow | Last run age | Expected gap | Action |",
        "| --- | --- | --- | --- |",
    ]
    for item in healed:
        lines.append(
            "| `%s` (%s) | %s | %s | dispatched on main |"
            % (
                item["file"],
                _short(item["name"], 120),
                _duration(item["age_minutes"]),
                _duration(item["gap_minutes"]),
            )
        )
    lines.extend(
        [
            "",
            "This issue is updated in place each time the own-repo healer "
            "dispatches a missed scheduled workflow.",
        ]
    )
    return "\n".join(lines) + "\n"


def update_summary_issue(client, healed, now):
    body = render_summary(healed, now)
    existing = find_summary_issue(client)
    if existing is not None:
        number = existing.get("number")
        payload = {"body": body}
        if str(existing.get("state") or "").lower() != "open":
            payload["state"] = "open"
        client.patch("/repos/%s/issues/%s" % (OWNED_REPO, number), payload)
        return "updated", number
    created = client.post(
        "/repos/%s/issues" % OWNED_REPO,
        {
            "title": ISSUE_TITLE,
            "body": body,
            "assignees": [OWNED_REPO.split("/", 1)[0]],
        },
    )
    number = created.get("number") if isinstance(created, dict) else None
    return "created", number


# --- one heal run ----------------------------------------------------------


def run(args, now=None, client=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    now = now.astimezone(dt.timezone.utc)
    try:
        repo = check_owned_repo(getattr(args, "repo", ""))
    except OwnershipError as error:
        print("Error: %s" % error, file=sys.stderr)
        return 1
    root = os.path.abspath(getattr(args, "root", ".") or ".")
    if not os.path.isdir(root):
        print("Error: %s: is not a directory" % root, file=sys.stderr)
        return 1
    state_path = os.path.abspath(getattr(args, "state", DEFAULT_STATE) or DEFAULT_STATE)
    try:
        raw_cooldown = getattr(args, "cooldown_minutes", DEFAULT_COOLDOWN_MINUTES)
        if isinstance(raw_cooldown, bool):
            raise ValueError("bool")
        cooldown = int(raw_cooldown)
        if cooldown < 0 or cooldown > MAX_COOLDOWN_MINUTES:
            raise ValueError("range")
    except (TypeError, ValueError):
        print(
            "Error: cooldown minutes must be a whole number from 0 to %d"
            % MAX_COOLDOWN_MINUTES,
            file=sys.stderr,
        )
        return 1
    dry_run = bool(getattr(args, "dry_run", False))
    try:
        state = trim_state(load_state(state_path, root, now))
    except (ValueError, OSError) as error:
        print("Error: %s" % error, file=sys.stderr)
        return 1
    workflows, summary, errors = discover_workflows(root, repo, now)
    print(
        "heal: schedule map: %d workflow file(s), %d clash(es), %d parse error(s)."
        % (summary["files"], summary["clashes"], summary["parse_errors"])
    )
    for error in errors:
        print("heal: skip %s" % error)
    if client is None:
        print("Error: no API client is available", file=sys.stderr)
        return 1
    healed = []
    skipped = 0
    for item in workflows:
        filename = item["file"]
        rel = item["rel"]
        if rel == SELF_WORKFLOW or filename == os.path.basename(SELF_WORKFLOW):
            print("heal: skip %s: this is the healer workflow." % filename)
            skipped += 1
            continue
        key = dispatch_key(repo, rel)
        if on_cooldown(state, key, now, cooldown):
            print(
                "heal: skip %s: on cooldown (not dispatched twice inside %s)."
                % (filename, _duration(cooldown))
            )
            skipped += 1
            continue
        if item["dispatchable"] is False:
            print("heal: skip %s: workflow has no workflow_dispatch trigger." % filename)
            skipped += 1
            continue
        if item["dispatchable"] is None:
            print("heal: skip %s: workflow cannot be parsed for dispatch." % filename)
            skipped += 1
            continue
        encoded = urllib.parse.quote(filename, safe="")
        runs_path = (
            "/repos/%s/actions/workflows/%s/runs"
            "?branch=main&status=completed&per_page=1" % (OWNED_REPO, encoded)
        )
        try:
            payload = client.get(runs_path)
        except LimitReached as error:
            print("heal: %s; stopped." % _short(error))
            return 0
        except Exception as error:  # noqa: BLE001 - one unreadable run list is plain
            print(
                "heal: skip %s: cannot read runs (%s)."
                % (filename, _short(error, 160))
            )
            skipped += 1
            continue
        try:
            newest = newest_run_time(payload, now)
        except ApiError as error:
            print(
                "heal: skip %s: cannot read runs (%s)."
                % (filename, _short(error, 160))
            )
            skipped += 1
            continue
        if newest is None:
            print("heal: skip %s: no completed run on main yet." % filename)
            skipped += 1
            continue
        age = max(0.0, (now - newest).total_seconds() / 60.0)
        gap = item["gap_minutes"]
        if age <= gap:
            print(
                "heal: skip %s: last run %s old, inside expected gap %s."
                % (filename, _duration(age), _duration(gap))
            )
            skipped += 1
            continue
        age_int = int(age)
        if dry_run:
            print(
                "heal: dry-run: would dispatch %s (%s): last run %s old, "
                "expected gap %s."
                % (filename, item["name"], _duration(age), _duration(gap))
            )
            continue
        dispatch_path = "/repos/%s/actions/workflows/%s/dispatches" % (
            OWNED_REPO,
            encoded,
        )
        try:
            client.post(dispatch_path, {"ref": "main"})
        except LimitReached as error:
            print("heal: %s; stopped." % _short(error))
            return 0
        except Exception as error:  # noqa: BLE001 - one failed dispatch is plain
            print(
                "heal: dispatch failed for %s (%s); skipped."
                % (filename, _short(error, 160))
            )
            skipped += 1
            continue
        stamp = _stamp(now)
        state["dispatches"][key] = stamp
        try:
            save_state(state_path, trim_state(state), root)
        except (ValueError, OSError) as error:
            print("Error: %s" % error, file=sys.stderr)
            return 1
        healed.append(
            {
                "file": filename,
                "name": item["name"],
                "age_minutes": age_int,
                "gap_minutes": gap,
            }
        )
        print(
            "heal: dispatched %s (%s): last run %s old, expected gap %s."
            % (filename, item["name"], _duration(age), _duration(gap))
        )
    if healed:
        try:
            action, number = update_summary_issue(client, healed, now)
            print(
                "heal: summary issue %s (#%s)." % (action, number)
            )
        except Exception as error:  # noqa: BLE001 - the dispatch already stands
            print(
                "heal: summary issue update failed (%s); dispatch stands."
                % _short(error, 160)
            )
    print(
        "heal: checked %d workflow(s); dispatched %d; skipped %d; dry_run=%s."
        % (len(workflows), len(healed), skipped, "true" if dry_run else "false")
    )
    return 0


def main(argv=None, client=None):
    parser = PlainArgumentParser(
        description="Dispatch missed scheduled workflows in KingVacua/pre-push-audit only."
    )
    parser.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY", ""),
        help="repository owner/name; must be KingVacua/pre-push-audit",
    )
    parser.add_argument("--root", default=".", help="repository checkout root")
    parser.add_argument(
        "--state",
        default=DEFAULT_STATE,
        help="cooldown state file (default status/heal.json)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print what would be dispatched and write no dispatch, state or issue",
    )
    parser.add_argument(
        "--cooldown-minutes",
        type=int,
        default=DEFAULT_COOLDOWN_MINUTES,
        help="do not dispatch the same workflow twice inside this many minutes",
    )
    try:
        args = parser.parse_args(argv)
    except ValueError as error:
        print("Error: %s" % error, file=sys.stderr)
        return 1
    try:
        check_owned_repo(args.repo)
    except OwnershipError as error:
        print("Error: %s" % error, file=sys.stderr)
        return 1
    token = ""
    for name in TOKEN_ENV_NAMES:
        token = os.environ.get(name, "").strip()
        if token:
            break
    if client is None and not token:
        print(
            "heal: GITHUB_TOKEN is not set; cannot check missed schedules.",
            file=sys.stderr,
        )
        return 1
    if client is None:
        client = Client(token)
    try:
        return run(args, client=client)
    except Exception as error:  # noqa: BLE001 - fail loud with one plain line
        print(
            "heal: cannot heal missed schedules (%s)." % _short(error, 300),
            file=sys.stderr,
        )
        return 1


# --- P62 checker -----------------------------------------------------------


def _read_text(path, limit=MAX_INPUT_BYTES):
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as handle:
        raw = handle.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("file is larger than the size limit")
    return raw.decode("utf-8")


def _line_of(text, needle):
    index = text.find(needle)
    if index < 0:
        return 1
    return text.count("\n", 0, index) + 1


def _test_names(text):
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return set()
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names.add(node.name)
    return names


def _thirty_minute_cron_problem(crons):
    """Return a problem string unless the crons fire at least every 30 minutes."""
    if not crons:
        return "workflow has no on.schedule cron; add a 30-minute schedule"
    try:
        pairs = set()
        for cron in crons:
            pairs.update(schedule_map.parse_cron(cron))
    except Exception as error:  # noqa: BLE001 - unreadable cron is a P62 finding
        return "cannot parse workflow cron: %s" % _short(error, 120)
    for hour in range(24):
        minutes = sorted(minute for h, minute in pairs if h == hour)
        if not minutes:
            return "schedule does not fire in UTC hour %02d; it must run every 30 minutes" % hour
        gaps = []
        for index, minute in enumerate(minutes):
            following = (
                minutes[index + 1] if index + 1 < len(minutes) else minutes[0] + 60
            )
            gaps.append(following - minute)
        if max(gaps) > 30:
            return (
                "schedule fires every %d minutes at UTC; it must run every 30 minutes"
                % max(gaps)
            )
    return None


def check_findings(root, repo_name=""):
    """Return P62 findings as tuples for scripts/check_all.py."""
    root = os.path.abspath(root)
    script_path = os.path.join(root, *SCRIPT_REL.split("/"))
    workflow_path = os.path.join(root, *SELF_WORKFLOW.split("/"))
    has_script = os.path.isfile(script_path)
    has_workflow = os.path.isfile(workflow_path)
    if not has_script and not has_workflow:
        return []

    def label(rel):
        return "%s/%s" % (repo_name, rel) if repo_name else rel

    findings = []
    if not has_script:
        findings.append(
            (
                label(SCRIPT_REL),
                1,
                RULE,
                "own-repo schedule healer script is missing (K-81).",
            )
        )
    if not has_workflow:
        findings.append(
            (
                label(SELF_WORKFLOW),
                1,
                RULE,
                "own-repo schedule healer workflow is missing; add a 30-minute "
                "workflow at .github/workflows/heal-schedules.yml (K-81).",
            )
        )
    if has_script:
        try:
            script_text = _read_text(script_path) or ""
        except (OSError, UnicodeDecodeError, ValueError) as error:
            findings.append(
                (
                    label(SCRIPT_REL),
                    1,
                    RULE,
                    "healer script cannot be read: %s (K-81)." % _short(error, 120),
                )
            )
            script_text = ""
        checks = (
            (
                r'(?m)^\s*OWNED_REPO\s*=\s*["\']KingVacua/pre-push-audit["\']\s*$',
                "OWNED_REPO must be exactly KingVacua/pre-push-audit so the healer "
                "can never dispatch another repository (K-81).",
                "OWNED_REPO",
            ),
            (
                r'(?m)^\s*DEFAULT_COOLDOWN_MINUTES\s*=\s*60\s*$',
                "DEFAULT_COOLDOWN_MINUTES must stay 60: the same workflow must not "
                "be dispatched twice inside one hour (K-81).",
                "DEFAULT_COOLDOWN_MINUTES",
            ),
            (
                r"--dry-run",
                "healer script must accept --dry-run so a manual run writes nothing (K-81).",
                "--dry-run",
            ),
            (
                r"schedule_map\.scan_local_repo\s*\(",
                "healer script must read the schedule map through schedule_map.scan_local_repo (K-81).",
                "scan_local_repo",
            ),
            (
                r'^\s*ISSUE_TITLE\s*=\s*["\']Missed schedule healing["\']\s*$',
                "healer script must keep the in-place summary issue title 'Missed schedule healing' (K-81).",
                "ISSUE_TITLE",
            ),
            (
                r"^\s*ISSUE_MARKER\s*=\s*[\"']<!-- schedule-heal-summary -->[\"']\s*$",
                "healer script must keep the summary issue marker <!-- schedule-heal-summary --> (K-81).",
                "ISSUE_MARKER",
            ),
        )
        for pattern, message, needle in checks:
            if script_text and not re.search(pattern, script_text, re.M):
                findings.append(
                    (
                        label(SCRIPT_REL),
                        _line_of(script_text, needle),
                        RULE,
                        message,
                    )
                )
    if has_workflow:
        try:
            workflow_text_value = _read_text(workflow_path) or ""
        except (OSError, UnicodeDecodeError, ValueError) as error:
            findings.append(
                (
                    label(SELF_WORKFLOW),
                    1,
                    RULE,
                    "healer workflow cannot be read: %s (K-81)." % _short(error, 120),
                )
            )
            workflow_text_value = ""
        if workflow_text_value:
            try:
                doc = workflow_text.load_yaml(workflow_text_value)
                data = doc.data if isinstance(doc.data, dict) else {}
            except Exception as error:  # noqa: BLE001 - unreadable workflow is a finding
                findings.append(
                    (
                        label(SELF_WORKFLOW),
                        1,
                        RULE,
                        "healer workflow cannot be parsed: %s (K-81)."
                        % _short(error, 120),
                    )
                )
                doc = None
                data = {}
            if doc is not None:
                triggers = data.get("on")
                if not isinstance(triggers, dict):
                    triggers = {}
                try:
                    crons = [
                        cron
                        for cron, _line in schedule_map.schedules_from_doc(doc)
                    ]
                except Exception as error:  # noqa: BLE001
                    crons = []
                    findings.append(
                        (
                            label(SELF_WORKFLOW),
                            1,
                            RULE,
                            "cannot read healer schedule: %s (K-81)."
                            % _short(error, 120),
                        )
                    )
                problem = _thirty_minute_cron_problem(crons)
                if problem:
                    findings.append(
                        (
                            label(SELF_WORKFLOW),
                            _line_of(workflow_text_value, "cron:"),
                            RULE,
                            problem + " (K-81).",
                        )
                    )
                dispatch = triggers.get("workflow_dispatch")
                if dispatch is None:
                    findings.append(
                        (
                            label(SELF_WORKFLOW),
                            1,
                            RULE,
                            "healer workflow needs workflow_dispatch so it can be run by hand (K-81).",
                        )
                    )
                else:
                    inputs = dispatch.get("inputs") if isinstance(dispatch, dict) else None
                    if not isinstance(inputs, dict) or "dry_run" not in inputs:
                        findings.append(
                            (
                                label(SELF_WORKFLOW),
                                1,
                                RULE,
                                "healer workflow needs a boolean dry_run input for a safe manual run (K-81).",
                            )
                        )
            needed = (
                "scripts/heal_own_schedules.py",
                "--dry-run",
                "github.token",
                "actions: write",
                "issues: write",
                "contents: write",
                "$GITHUB_REPOSITORY",
                "GITHUB_TOKEN is not set",
            )
            for needle in needed:
                if needle not in workflow_text_value:
                    findings.append(
                        (
                            label(SELF_WORKFLOW),
                            _line_of(workflow_text_value, "name:"),
                            RULE,
                            "healer workflow is missing `%s`; it must use the built-in "
                            "token, own repository only, dry-run, dispatch and issue "
                            "write scopes (K-81)." % needle,
                        )
                    )
    test_path = os.path.join(root, *TEST_REL.split("/"))
    if has_script or has_workflow:
        try:
            test_text_value = _read_text(test_path)
        except (OSError, UnicodeDecodeError, ValueError):
            test_text_value = None
        names = _test_names(test_text_value) if test_text_value else set()
        for required in REQUIRED_TESTS:
            if required not in names:
                findings.append(
                    (
                        label(TEST_REL),
                        1,
                        RULE,
                        "healer safety test `%s` is missing (K-81)." % required,
                    )
                )
    unique, seen = [], set()
    for item in findings:
        if item not in seen:
            seen.add(item)
            unique.append(item)
    unique.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    return unique


def check(root, repo_name=""):
    return [
        "%s:%d: %s %s" % (label, line, rule, message)
        for label, line, rule, message in check_findings(root, repo_name)
    ]


if __name__ == "__main__":
    sys.exit(main())
