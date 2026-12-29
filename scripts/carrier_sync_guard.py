#!/usr/bin/env python3
"""Guard a shared-file carrier sync in three ordered steps (K-162 / P115).

Usage:
    python3 scripts/carrier_sync_guard.py --repo KingVacua/<repo> --branch <sync-branch>
    python3 scripts/carrier_sync_guard.py --repo KingVacua/<repo> --branch <sync-branch> --dry-run
    python3 scripts/carrier_sync_guard.py --drift-report --dry-run --clones clones

Steps, stopped on the first failure:
  a. Prove the sync branch exists and that the diff from main changes only one
     or more shared copy paths for this repo from config/shared-files.json,
     plus expected generated docs. Reject every other path.
  b. Detect the target repo's own test command from its files (package.json
     scripts.test, a Makefile test target, or a pytest config), clone the sync
     branch fresh, and run the command with a time cap.
  c. After merge, read the newest main workflow runs on the new main SHA and
     fail if any run is failure, timed_out or startup_failure, or if a run is
     not complete yet.

A dry run only reads remote refs and branch files. It prints every step it
would take and does not run tests or write to any repository.

Drift report mode (`--drift-report`) is read-only and needs `--dry-run`. It
reads the shared-files table and every contract repository checkout in
`--clones`, compares each shared file copy with the canonical copy in this
repository (including the template render and schedule modes), and prints one
row per repository. An optional `--unreadable FILE` JSON object marks a
repository as unreadable with its reason. `--json` prints the rows as JSON.

When step b finds no test command the guard fails plainly with no merge. Add a
real test command to the target repository first; never merge with a red or
skipped step.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_TABLE = os.path.join(ROOT, "config", "shared-files.json")
DEFAULT_TIMEOUT = 600
MAX_TIMEOUT = 1800
BAD_CONCLUSIONS = ("failure", "timed_out", "startup_failure")
BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
MAKE_TEST_RE = re.compile(r"(?m)^test\s*:(?!=)")
GENERATED_DOCS = {
    "plans/knowledge/ci-causes.md": ("docs/RUNBOOK.md", "reports/no-automated-guard.md"),
}


class GuardError(RuntimeError):
    """A guard step failed. The message is one plain line for the operator."""


def fail(message):
    raise GuardError(" ".join(str(message).split()))


def tail(text, limit=1200):
    clean = (text or "").strip()
    if len(clean) <= limit:
        return clean
    return clean[-limit:]


def load_table(path=None):
    table_path = path or DEFAULT_TABLE
    try:
        with open(table_path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as error:
        fail("cannot read shared-files table %s: %s" % (table_path, error))
    if not isinstance(data, dict) or not isinstance(data.get("files"), list):
        fail("shared-files table %s has no files list" % table_path)
    return data


def known_repositories(table):
    repos = set()
    canonical = table.get("canonical_repo")
    if isinstance(canonical, str) and canonical:
        repos.add(canonical)
    for entry in table.get("files", []):
        if not isinstance(entry, dict):
            continue
        for repo in entry.get("repos", []):
            if isinstance(repo, str):
                repos.add(repo)
    return sorted(repos)


def validate_repo(repo, table):
    if not isinstance(repo, str) or repo not in known_repositories(table):
        fail(
            "unknown repository %r; use one of the 18 contract repositories, for example KingVacua/automations"
            % (repo,)
        )
    return repo


def validate_branch(branch):
    if not isinstance(branch, str) or not branch or ".." in branch or not BRANCH_RE.match(branch):
        fail("invalid sync branch name %r" % (branch,))
    return branch


def shared_paths_for_repo(repo, table):
    paths = set()
    canonical_repo = table.get("canonical_repo")
    for entry in table.get("files", []):
        if not isinstance(entry, dict) or repo not in entry.get("repos", []):
            continue
        copy = entry.get("copy")
        if isinstance(copy, str) and copy:
            paths.add(copy)
        if repo == canonical_repo:
            canonical = entry.get("canonical")
            if isinstance(canonical, str) and canonical:
                paths.add(canonical)
    return paths


def remote_for(repo):
    return "https://github.com/%s.git" % repo


def run_process(command, cwd=None, timeout=300, env=None):
    try:
        return subprocess.run(
            command,
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except FileNotFoundError as error:
        fail("command not found: %s (%s)" % (command[0], error))
    except subprocess.TimeoutExpired:
        fail("command timed out after %d seconds: %s" % (timeout, " ".join(command)))


def run_git(args, cwd=None, timeout=300, check=True):
    result = run_process(["git"] + list(args), cwd=cwd, timeout=timeout)
    if check and result.returncode != 0:
        detail = tail(result.stderr or result.stdout)
        fail("git %s failed: %s" % (" ".join(args[:3]), detail or "exit %d" % result.returncode))
    return result


def branch_exists(remote, branch):
    result = run_git(
        ["ls-remote", "--heads", remote, "refs/heads/%s" % branch],
        timeout=180,
    )
    return bool(result.stdout.strip())


@contextlib.contextmanager
def history_clone(remote, workdir):
    """Clone enough history to compare a branch with main; blobless when possible."""
    result = run_process(
        ["git", "clone", "--quiet", "--no-checkout", "--filter=blob:none", remote, workdir],
        timeout=300,
    )
    if result.returncode != 0:
        shutil.rmtree(workdir, ignore_errors=True)
        run_git(["clone", "--quiet", "--no-checkout", remote, workdir], timeout=300)
    yield workdir


def parse_name_status(output):
    changes = []
    for raw in (output or "").splitlines():
        if not raw.strip():
            continue
        parts = raw.split("\t")
        status = parts[0].strip()
        if len(parts) < 2:
            continue
        path = parts[-1].strip()
        changes.append((status, path))
    return changes


def expected_generated_docs(shared_changed, extra=()):
    docs = set(extra or ())
    for path in shared_changed:
        docs.update(GENERATED_DOCS.get(path, ()))
    return docs


def classify_changes(changes, shared_paths, shared_file=None, allow_generated=()):
    deleted = [path for status, path in changes if status.startswith("D")]
    changed = [path for _status, path in changes]
    allowed_shared = set(shared_paths)
    if shared_file:
        allowed_shared.add(shared_file)
    shared_changed = [path for path in changed if path in allowed_shared]
    if deleted:
        fail(
            "step a failed: the sync branch deletes file(s): %s; a sync copies bytes and does not delete"
            % ", ".join(sorted(set(deleted)))
        )
    if not shared_changed:
        fail(
            "step a failed: no shared file for this repository changed in the sync branch; expected one of: %s"
            % (", ".join(sorted(allowed_shared)) or "(none)")
        )
    if shared_file and shared_file not in shared_changed:
        fail(
            "step a failed: expected shared file %s did not change; changed shared file(s): %s"
            % (shared_file, ", ".join(shared_changed))
        )
    generated_allowed = expected_generated_docs(shared_changed, allow_generated)
    generated_changed = []
    outside = []
    for path in changed:
        if path in shared_changed:
            continue
        if path in generated_allowed:
            generated_changed.append(path)
        else:
            outside.append(path)
    if outside:
        fail(
            "step a failed: changed file(s) outside the shared file and its expected generated docs: %s"
            % ", ".join(sorted(outside))
        )
    return shared_changed, generated_changed


def scope_branch(repo, branch, table_path=None, remote=None, shared_file=None, allow_generated=()):
    table = load_table(table_path)
    validate_repo(repo, table)
    validate_branch(branch)
    remote = remote or remote_for(repo)
    if not branch_exists(remote, branch):
        fail("step a failed: sync branch %s does not exist in %s" % (branch, repo))
    workdir = tempfile.mkdtemp(prefix="carrier-sync-scope-")
    try:
        with history_clone(remote, workdir):
            run_git(
                [
                    "fetch",
                    "--quiet",
                    "origin",
                    "refs/heads/main:refs/remotes/origin/main",
                    "refs/heads/%s:refs/remotes/origin/%s" % (branch, branch),
                ],
                cwd=workdir,
                timeout=300,
            )
            main_sha = run_git(["rev-parse", "refs/remotes/origin/main"], cwd=workdir).stdout.strip()
            branch_sha = run_git(
                ["rev-parse", "refs/remotes/origin/%s" % branch], cwd=workdir
            ).stdout.strip()
            ancestor = run_git(
                ["merge-base", "--is-ancestor", branch_sha, main_sha],
                cwd=workdir,
                check=False,
            )
            merged = ancestor.returncode == 0
            merge_sha = None
            if merged:
                merges = run_git(
                    ["rev-list", "--merges", "--ancestry-path", "--reverse", "%s..%s" % (branch_sha, main_sha)],
                    cwd=workdir,
                ).stdout.split()
                if merges:
                    merge_sha = merges[0]
                    diff = run_git(
                        ["diff", "--name-status", "%s^1" % merge_sha, merge_sha],
                        cwd=workdir,
                        timeout=300,
                    ).stdout
                else:
                    merge_sha = main_sha
                    diff = run_git(
                        ["diff", "--name-status", "%s^" % branch_sha, branch_sha],
                        cwd=workdir,
                        timeout=300,
                    ).stdout
            else:
                merge_base = run_git(
                    ["merge-base", main_sha, branch_sha], cwd=workdir
                ).stdout.strip()
                diff = run_git(
                    ["diff", "--name-status", merge_base, branch_sha],
                    cwd=workdir,
                    timeout=300,
                ).stdout
            changes = parse_name_status(diff)
            shared_changed, generated_changed = classify_changes(
                changes,
                shared_paths_for_repo(repo, table),
                shared_file=shared_file,
                allow_generated=allow_generated,
            )
            return {
                "repo": repo,
                "branch": branch,
                "remote": remote,
                "workdir": workdir,
                "table": table,
                "main_sha": main_sha,
                "branch_sha": branch_sha,
                "merged": merged,
                "merge_sha": merge_sha,
                "changes": changes,
                "shared_changed": shared_changed,
                "generated_changed": generated_changed,
            }
    except Exception:
        shutil.rmtree(workdir, ignore_errors=True)
        raise


def disk_reader(root):
    def read(path):
        full = os.path.join(root, path)
        if not os.path.isfile(full):
            return None
        try:
            with open(full, encoding="utf-8") as handle:
                return handle.read()
        except (OSError, UnicodeError):
            return ""

    return read


def git_reader(workdir, ref):
    def read(path):
        result = run_git(["show", "%s:%s" % (ref, path)], cwd=workdir, check=False)
        if result.returncode != 0:
            return None
        return result.stdout

    return read


def detect_test_command(read_file, repo=""):
    """Return (command, source) from package.json, Makefile or pytest config."""
    package_text = read_file("package.json")
    if package_text is not None:
        try:
            package = json.loads(package_text)
        except ValueError:
            fail("step b failed: package.json is not valid JSON in %s" % repo)
        scripts = package.get("scripts") if isinstance(package, dict) else None
        test_script = scripts.get("test") if isinstance(scripts, dict) else None
        if isinstance(test_script, str) and test_script.strip():
            return ["npm", "test"], "package.json scripts.test"
    for makefile in ("Makefile", "makefile", "GNUmakefile"):
        make_text = read_file(makefile)
        if make_text is not None and MAKE_TEST_RE.search(make_text):
            return ["make", "test"], "%s test target" % makefile
    for cfg, marker in (
        ("pytest.ini", "[pytest]"),
        ("pyproject.toml", "[tool.pytest.ini_options]"),
        ("setup.cfg", "[tool:pytest]"),
        ("tox.ini", "[pytest]"),
    ):
        cfg_text = read_file(cfg)
        if cfg_text is not None and marker in cfg_text:
            return ["python3", "-m", "pytest"], "%s (%s)" % (cfg, marker)
    fail(
        "step b failed: no test command found for %s in package.json scripts.test, a Makefile test target, or a pytest config; add a real test command and do not merge"
        % (repo or "the repository")
    )


def run_branch_tests(repo, branch, remote, timeout=DEFAULT_TIMEOUT, dry_run=False, workdir=None):
    validate_branch(branch)
    if timeout < 1 or timeout > MAX_TIMEOUT:
        fail("timeout must be between 1 and %d seconds" % MAX_TIMEOUT)
    if dry_run:
        if not workdir:
            fail("dry-run test detection needs the branch checkout")
        command, source = detect_test_command(git_reader(workdir, "origin/%s" % branch), repo)
        return command, source, None
    clone_dir = tempfile.mkdtemp(prefix="carrier-sync-tests-")
    try:
        run_git(
            ["clone", "--quiet", "--depth", "1", "--branch", branch, remote, clone_dir],
            timeout=300,
        )
        command, source = detect_test_command(disk_reader(clone_dir), repo)
        started = time.monotonic()
        result = run_process(command, cwd=clone_dir, timeout=timeout)
        elapsed = time.monotonic() - started
        if result.returncode != 0:
            detail = tail(result.stderr or result.stdout)
            fail(
                "step b failed: test command %r exited %d after %.1fs for %s: %s"
                % (" ".join(command), result.returncode, elapsed, repo, detail)
            )
        return command, source, elapsed
    finally:
        shutil.rmtree(clone_dir, ignore_errors=True)


def fetch_runs(repo, sha):
    query = urllib.parse.urlencode({"head_sha": sha, "per_page": 100})
    url = "https://api.github.com/repos/%s/actions/runs?%s" % (repo, query)
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "carrier-sync-guard",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = "Bearer %s" % token
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, ValueError, OSError) as error:
        fail("step c failed: cannot read workflow runs for %s at %s: %s" % (repo, sha, error))
    runs = data.get("workflow_runs") if isinstance(data, dict) else None
    if not isinstance(runs, list):
        fail("step c failed: workflow runs response for %s at %s has no workflow_runs list" % (repo, sha))
    return [
        run
        for run in runs
        if isinstance(run, dict)
        and run.get("head_sha") == sha
        and run.get("head_branch") in (None, "main")
    ]


def evaluate_runs(runs, sha):
    if not runs:
        fail("step c failed: no workflow runs found on main for %s" % sha)
    bad = []
    pending = []
    for run in runs:
        name = str(run.get("name") or run.get("workflow_id") or "workflow")
        conclusion = str(run.get("conclusion") or "").lower()
        status = str(run.get("status") or "").lower()
        url = str(run.get("html_url") or "")
        if conclusion in BAD_CONCLUSIONS:
            bad.append(("%s=%s %s" % (name, conclusion, url)).strip())
        elif status != "completed" or not conclusion:
            pending.append(("%s=%s %s" % (name, status or "unknown", url)).strip())
    if bad:
        fail("step c failed: red workflow run(s) on main for %s: %s" % (sha, "; ".join(bad)))
    if pending:
        fail("step c failed: workflow run(s) on main for %s are not complete yet: %s" % (sha, "; ".join(pending)))
    return len(runs)


def check_main_runs(repo, sha, fetcher=None):
    if not re.match(r"^[0-9a-f]{40}$", str(sha or "")):
        fail("step c failed: main SHA must be a 40-character lowercase commit SHA, got %r" % (sha,))
    runs = (fetcher or fetch_runs)(repo, sha)
    return evaluate_runs(runs, sha)


def current_main_sha(repo, remote=None):
    remote = remote or remote_for(repo)
    result = run_git(["ls-remote", "--heads", remote, "refs/heads/main"], timeout=180)
    line = result.stdout.strip().splitlines()
    if not line:
        fail("cannot read main SHA for %s" % repo)
    return line[0].split()[0]


DRIFT_STATES = ("in sync", "behind", "missing file", "unreadable")


def drift_state(message):
    """Return the report state for one shared-file finding message."""
    text = str(message or "")
    low = text.lower()
    if "cannot be read" in low or "cannot be compared" in low or "cannot read" in low:
        return "unreadable"
    if " is missing from " in text or " does not exist" in low:
        return "missing file"
    return "behind"


def clean_problem(message, limit=400):
    """Return one short plain line for the first problem of a repository."""
    text = " ".join(str(message or "").split())
    text = re.sub(r"\s*\(K-\d+\)\.\s*$", "", text)
    text = text.split(" Sync through a PR after ")[0].strip()
    if text and not text.endswith("."):
        text += "."
    if len(text) > limit:
        text = text[: limit - 3].rstrip() + "..."
    return text or "none"


def drift_rows(findings, repos, unreadable=None):
    """Turn shared-drift findings into one row per contract repository.

    Each row is {"repo", "state", "first_problem"}. `unreadable` maps a
    repository name to the reason it could not be read.
    """
    if not isinstance(repos, (list, tuple)) or not repos:
        fail("drift report needs the contract repository list")
    reasons = unreadable if isinstance(unreadable, dict) else {}
    by_repo = {}
    for item in findings or []:
        if not isinstance(item, (tuple, list)) or len(item) < 4:
            continue
        label, _line, _rule, message = item[0], item[1], item[2], item[3]
        text = str(message)
        repo = None
        for name in repos:
            if label == name or str(label).startswith(name + "/"):
                repo = name
                break
        if repo is None:
            for name in repos:
                if name in text:
                    repo = name
                    break
        if repo is None:
            continue
        by_repo.setdefault(repo, []).append(text)
    rows = []
    for repo in repos:
        reason = reasons.get(repo)
        if isinstance(reason, str) and reason.strip():
            rows.append(
                {
                    "repo": repo,
                    "state": "unreadable",
                    "first_problem": clean_problem(reason),
                }
            )
            continue
        messages = by_repo.get(repo, [])
        if not messages:
            rows.append({"repo": repo, "state": "in sync", "first_problem": "none"})
            continue
        state = "behind"
        for message in messages:
            found = drift_state(message)
            if found == "unreadable":
                state = "unreadable"
                break
            if found == "missing file":
                state = "missing file"
        rows.append(
            {
                "repo": repo,
                "state": state,
                "first_problem": clean_problem(messages[0]),
            }
        )
    return rows


def load_unreadable(path):
    """Read the optional JSON map of repository name to unreadable reason."""
    if not path:
        return {}
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as error:
        fail("cannot read unreadable list %s: %s" % (path, error))
    if not isinstance(data, dict):
        fail("unreadable list %s must be a JSON object" % path)
    clean = {}
    for repo, reason in data.items():
        if not isinstance(repo, str) or not isinstance(reason, str):
            fail("unreadable list %s must map repository names to reasons" % path)
        clean[repo] = reason
    return clean


def drift_scan(clones, table_path=None, contract_path=None, unreadable=None, scan=None):
    """Read every contract repository in `clones` for shared-file drift.

    This is read-only. It returns one row per contract repository.
    """
    import check_shared_drift as shared

    if not os.path.isdir(clones):
        fail("drift report needs a clones folder, got %r" % (clones,))
    table = load_table(table_path)
    repos = known_repositories(table)
    root = ROOT
    contract = contract_path or os.path.join(root, "contract", "contract.json")
    if scan is None:
        scan = shared.check_findings
    reasons = dict(unreadable or {})
    findings = []
    for repo in repos:
        clone = shared.find_clone(clones, repo)
        if not clone or not os.path.isdir(clone):
            reasons.setdefault(repo, "repository checkout is missing in the clones folder")
            continue
        try:
            findings.extend(
                scan(
                    clone,
                    repo_name=repo,
                    table_path=table_path,
                    canonical_dir=root,
                    contract_path=contract,
                )
            )
        except Exception as error:  # noqa: BLE001 - one unreadable repo must not stop the report
            reasons[repo] = "repository could not be read (%s)" % error
    return drift_rows(findings, repos, reasons)


def build_parser():
    parser = argparse.ArgumentParser(
        description="Guard a shared-file carrier sync: branch scope, target tests, main runs."
    )
    parser.add_argument("--repo", default=None, help="target repository, for example KingVacua/automations")
    parser.add_argument("--branch", default=None, help="sync branch name, for example sync/selfcheck-hardening")
    parser.add_argument("--dry-run", action="store_true", help="read and print what each step would do")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="test command time cap in seconds")
    parser.add_argument("--main-sha", default=None, help="new main SHA for step c")
    parser.add_argument("--shared-file", default=None, help="require this exact changed shared file")
    parser.add_argument("--allow-generated", action="append", default=[], help="expected generated doc path")
    parser.add_argument("--remote", default=None, help="override git remote URL (tests and local clones)")
    parser.add_argument("--table", default=None, help="shared-files table path")
    parser.add_argument("--drift-report", action="store_true", help="read every contract repository for shared-file drift; needs --dry-run")
    parser.add_argument("--clones", default=None, help="folder with the contract repository checkouts for --drift-report")
    parser.add_argument("--unreadable", default=None, help="JSON file with repository names and unreadable reasons")
    parser.add_argument("--json", action="store_true", help="print --drift-report rows as JSON")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if args.drift_report:
            if not args.dry_run:
                fail("drift report is read-only; pass --dry-run")
            if not args.clones:
                fail("drift report needs --clones DIR")
            unreadable = load_unreadable(args.unreadable)
            rows = drift_scan(args.clones, table_path=args.table, unreadable=unreadable)
            if args.json:
                print(json.dumps({"repos": rows}, indent=2))
            else:
                for row in rows:
                    print("%s | %s | %s" % (row["repo"], row["state"], row["first_problem"]))
            return 0
        if not args.repo:
            fail("--repo is required")
        if not args.branch:
            fail("--branch is required")
        scope = scope_branch(
            args.repo,
            args.branch,
            table_path=args.table,
            remote=args.remote,
            shared_file=args.shared_file,
            allow_generated=args.allow_generated,
        )
        workdir = scope["workdir"]
        try:
            print(
                "carrier sync guard: repo=%s branch=%s dry_run=%s"
                % (args.repo, args.branch, "yes" if args.dry_run else "no")
            )
            print(
                "step a ok: branch exists; shared changed: %s; generated docs: %s"
                % (
                    ", ".join(scope["shared_changed"]),
                    ", ".join(scope["generated_changed"]) or "none",
                )
            )
            command, source, elapsed = run_branch_tests(
                args.repo,
                args.branch,
                scope["remote"],
                timeout=args.timeout,
                dry_run=args.dry_run,
                workdir=workdir,
            )
            if args.dry_run:
                print(
                    "step b would run: %r from %s in a fresh clone of %s (timeout %ds)"
                    % (" ".join(command), source, args.branch, args.timeout)
                )
            else:
                print(
                    "step b ok: command %r from %s passed in %.1fs (limit %ds)"
                    % (" ".join(command), source, elapsed, args.timeout)
                )
            target_sha = args.main_sha or scope.get("merge_sha")
            if args.dry_run:
                if target_sha:
                    print(
                        "step c would read: newest main workflow runs for %s at %s; fail on failure, timed_out or startup_failure"
                        % (args.repo, target_sha)
                    )
                else:
                    print(
                        "step c would read: newest main workflow runs for %s on the new main SHA after merge; fail on failure, timed_out or startup_failure"
                        % args.repo
                    )
                return 0
            if not target_sha:
                print(
                    "step c pending: branch is not merged yet; merge only after steps a and b pass, then rerun this command."
                )
                return 0
            count = check_main_runs(args.repo, target_sha)
            print("step c ok: %d main workflow run(s) on %s passed" % (count, target_sha))
            return 0
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
    except GuardError as error:
        print("carrier sync guard: FAIL: %s" % error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
