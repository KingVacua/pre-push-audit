#!/usr/bin/env python3
"""Give every repository a score and one next step, in an achievement style.

The calculator reads a folder of checkouts, the repo contract, and the
achievement catalog. Each achievement is a fact it can see in the checkout:
README, contract files, tests, docs, hook, clean workflows, self-check and
health. An achievement that does not apply to a repo (tests in a repo with no
code, self-heal in a repo with no schedule) is left out of that repo's total,
so the level is fair for every kind of repo.

Usage:
    python3 scripts/achievements.py calc <checkout> [--json]
    python3 scripts/achievements.py report <clones-dir> \\
        --out status/achievements.json --markdown reports/achievements.md

`calc` scores one checkout. `report` scores every repo in the contract and
writes one JSON file and one Markdown scoreboard. The weekly audit runs the
report and appends it to the audit report.

No token, no network. Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import ast
import datetime as dt
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_CATALOG = os.path.join(ROOT, "achievements", "catalog.json")
DEFAULT_CONTRACT = os.path.join(ROOT, "contract", "contract.json")
DEFAULT_OUT = os.path.join(ROOT, "status", "achievements.json")
SCHEMA = 1

import check_all  # noqa: E402
import collect_rules  # noqa: E402
import contract  # noqa: E402
import report_safety as safety  # noqa: E402

MAX_INPUT_BYTES = safety.MAX_INPUT_BYTES
REPO_PART = re.compile(r"^[A-Za-z0-9_.-]+$")

APPLIES = ("all", "active", "code", "workflows", "scheduled")
CHECKS = ("readme", "contract", "clean-workflows", "hook", "tests", "docs", "self-heal", "all-green")
ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
HEADING = re.compile(r"(?m)^#\s+\S")
SCHEDULE = re.compile(r"(?m)^\s*schedule:\s*(?:#.*)?$")
SOLIDITY_TEST = re.compile(r"\bfunction\s+test[A-Za-z0-9_]*\s*\(")
JS_TEST = re.compile(r"(?<![\w.$])(?:test|it)\s*\(")

SKIP_DIRS = {
    ".git",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
    ".venv",
    "__pycache__",
    "build",
    "clones",
    "dist",
    "env",
    "node_modules",
    "site-packages",
    "venv",
}

CODE_EXT = {
    ".cjs",
    ".go",
    ".js",
    ".jsx",
    ".mjs",
    ".py",
    ".rs",
    ".sh",
    ".sol",
    ".sql",
    ".ts",
    ".tsx",
}

APPLIES_TEXT = {
    "all": "every repo",
    "active": "every repo with a role",
    "code": "repos with code",
    "workflows": "repos with a workflow",
    "scheduled": "repos with a schedule",
}


class AchievementError(RuntimeError):
    """The catalog or the folder cannot be used, so no score is safe."""


# --- the catalog -----------------------------------------------------------


def read_text(path):
    return safety.read_text(path, allow_empty=True)


def load_catalog(path=None):
    """Read the catalog and validate it. Raise AchievementError when it is wrong."""
    path = path or DEFAULT_CATALOG
    try:
        data = safety.read_json(path)
    except ValueError as error:
        raise AchievementError(str(error)) from error
    problems = validate_catalog(data)
    if problems:
        raise AchievementError("%s: %s" % (path, "; ".join(problems)))
    return data


def load_contract(path=None):
    """Read and validate the contract safely."""
    path = path or DEFAULT_CONTRACT
    try:
        data = safety.read_json(path)
    except ValueError as error:
        raise AchievementError(str(error)) from error
    if not isinstance(data, dict):
        raise AchievementError("%s: the contract must be an object" % path)
    problems = contract.validate(data, os.path.dirname(path))
    if problems:
        raise AchievementError("%s: %s" % (path, "; ".join(problems)))
    for repo_name in sorted(data.get("repos") or {}):
        try:
            safety.validate_repo_name(repo_name)
        except ValueError as error:
            raise AchievementError("%s: %s" % (path, error)) from error
    return data


def validate_catalog(data):
    """Return a list of problems; an empty list means the catalog is usable."""
    if not isinstance(data, dict):
        return ["the catalog must be an object"]
    problems = []
    if data.get("schema_version") != SCHEMA:
        problems.append("schema_version must be %d" % SCHEMA)

    levels = data.get("levels")
    if not isinstance(levels, list) or not levels:
        problems.append("`levels` must be a non-empty list")
    else:
        numbers = set()
        previous = -1
        for index, level in enumerate(levels):
            if not isinstance(level, dict):
                problems.append("level %d must be an object" % index)
                continue
            number = level.get("number")
            name = level.get("name")
            minimum = level.get("min_percent")
            if not isinstance(number, int):
                problems.append("level %d: number must be an integer" % index)
            elif number in numbers:
                problems.append("level %d: number %d is repeated" % (index, number))
            else:
                numbers.add(number)
            if not isinstance(name, str) or not name.strip():
                problems.append("level %d: name is required" % index)
            if not isinstance(minimum, (int, float)) or isinstance(minimum, bool):
                problems.append("level %d: min_percent must be a number" % index)
            elif not 0 <= minimum <= 100:
                problems.append("level %d: min_percent must be from 0 to 100" % index)
            else:
                if minimum < previous:
                    problems.append("levels must be in rising min_percent order")
                previous = minimum
                if index == 0 and minimum != 0:
                    problems.append("the first level must start at 0 percent")
                if index == len(levels) - 1 and minimum != 100:
                    problems.append("the last level must start at 100 percent")

    achievements = data.get("achievements")
    if not isinstance(achievements, list) or not achievements:
        problems.append("`achievements` must be a non-empty list")
        return problems
    seen = set()
    for index, spec in enumerate(achievements):
        if not isinstance(spec, dict):
            problems.append("achievement %d must be an object" % index)
            continue
        key = spec.get("id")
        if not isinstance(key, str) or not ID.match(key):
            problems.append("achievement %d: id must be lowercase letters, digits and dashes" % index)
        elif key in seen:
            problems.append("achievement %d: id %s is repeated" % (index, key))
        else:
            seen.add(key)
        if not isinstance(spec.get("name"), str) or not spec["name"].strip():
            problems.append("achievement %s: name is required" % (key or index))
        if not isinstance(spec.get("description"), str) or not spec["description"].strip():
            problems.append("achievement %s: description is required" % (key or index))
        xp = spec.get("xp")
        if not isinstance(xp, int) or isinstance(xp, bool) or xp <= 0:
            problems.append("achievement %s: xp must be a positive integer" % (key or index))
        if spec.get("applies") not in APPLIES:
            problems.append("achievement %s: applies must be one of %s" % (key or index, ", ".join(APPLIES)))
        check = spec.get("check")
        if not isinstance(check, dict) or check.get("type") not in CHECKS:
            problems.append("achievement %s: check type must be one of %s" % (key or index, ", ".join(CHECKS)))
            continue
        if check["type"] in ("tests", "docs"):
            minimum = check.get("min")
            if not isinstance(minimum, int) or isinstance(minimum, bool) or minimum <= 0:
                problems.append("achievement %s: %s needs a positive integer `min`" % (key or index, check["type"]))
        if not isinstance(spec.get("action"), str) or not spec["action"].strip():
            problems.append("achievement %s: action is required" % (key or index))
    return problems


# --- facts from one checkout -----------------------------------------------


def walk_files(root):
    """Every file in the checkout, as slash-separated paths relative to root."""
    out = []
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(directory for directory in dirs if directory not in SKIP_DIRS)
        for name in sorted(files):
            rel = os.path.relpath(os.path.join(base, name), root).replace(os.sep, "/")
            out.append(rel)
    return out


def has_code(files, role):
    """True when the repo holds source code that is not only the hook or tests."""
    if role == "none":
        return False
    for rel in files:
        low = rel.lower()
        if low.startswith(".github/") or low.startswith("hooks/") or low == "install.sh":
            continue
        parts = low.split("/")
        if any(part in ("test", "tests", "__tests__", "node_modules", "vendor") for part in parts[:-1]):
            continue
        if os.path.splitext(low)[1] in CODE_EXT:
            return True
    return False


def count_tests(root):
    """Count collected tests in Python, Solidity and JavaScript test files."""
    breakdown = {"python": 0, "solidity": 0, "javascript": 0}
    for rel in collect_rules.test_files(root):
        try:
            tree = ast.parse(read_text(os.path.join(root, *rel.split("/"))))
        except (OSError, ValueError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
                breakdown["python"] += 1
    for rel in walk_files(root):
        low = rel.lower()
        path = os.path.join(root, *rel.split("/"))
        if low.endswith(".sol"):
            in_test_folder = any(part in ("test", "tests") for part in low.split("/")[:-1])
            if not (in_test_folder or low.endswith(".t.sol")):
                continue
            try:
                breakdown["solidity"] += len(SOLIDITY_TEST.findall(read_text(path)))
            except (OSError, ValueError):
                continue
            continue
        is_js_test = (
            low.endswith((".test.js", ".test.mjs", ".test.cjs", ".test.ts", ".test.tsx",
                          ".spec.js", ".spec.mjs", ".spec.ts", ".spec.tsx"))
            or "__tests__/" in low
        )
        if not is_js_test:
            continue
        try:
            breakdown["javascript"] += len(JS_TEST.findall(read_text(path)))
        except (OSError, ValueError):
            continue
    return sum(breakdown.values()), breakdown


def read_health(root, repo_name):
    """The failed workflows from status/health.json, or why it cannot be read."""
    path = os.path.join(root, "status", "health.json")
    if not os.path.isfile(path):
        return {"present": False, "failed": [], "error": None}
    try:
        data = safety.read_json(path)
    except ValueError as error:
        return {
            "present": True,
            "failed": [],
            "error": "status/health.json cannot be used: %s" % safety.one_line(error),
        }
    rows = data.get("repos") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not rows:
        return {"present": True, "failed": [], "error": "status/health.json has no repos list."}
    own = next((row for row in rows if isinstance(row, dict) and row.get("repo") == repo_name), rows[0])
    if not isinstance(own, dict):
        return {"present": True, "failed": [], "error": "status/health.json has no repo object."}
    raw_failed = own.get("failed", [])
    if raw_failed is None:
        raw_failed = []
    if not isinstance(raw_failed, list):
        return {
            "present": True,
            "failed": [],
            "error": "status/health.json failed must be a list.",
        }
    names = []
    for item in raw_failed:
        if isinstance(item, dict):
            names.append(safety.safe_text(item.get("workflow") or item.get("file") or "workflow"))
        elif isinstance(item, str):
            names.append(safety.safe_text(item))
        else:
            return {
                "present": True,
                "failed": [],
                "error": "status/health.json failed entries must be objects or text.",
            }
    return {"present": True, "failed": names, "error": None}


def collect_facts(root, repo_name, contract_data, folder):
    """Every fact the catalog can ask about, from one checkout."""
    files = walk_files(root)
    plan = contract.plan(root, repo_name, contract_data, folder)
    spec = contract_data["repos"].get(repo_name) or {}
    role = spec.get("role")

    readme = False
    readme_path = next((rel for rel in files if rel.lower() == "readme.md"), None)
    if readme_path:
        try:
            readme = bool(HEADING.search(read_text(os.path.join(root, readme_path))))
        except (OSError, ValueError):
            readme = False

    workflows = [
        rel for rel in files
        if rel.startswith(".github/workflows/") and rel.lower().endswith((".yml", ".yaml"))
    ]
    scheduled = False
    for rel in workflows:
        try:
            if SCHEDULE.search(read_text(os.path.join(root, *rel.split("/")))):
                scheduled = True
                break
        except (OSError, ValueError):
            continue

    tests, breakdown = count_tests(root)
    docs = [
        rel for rel in files
        if rel.lower().endswith(".md")
        and not rel.lower().startswith(".github/")
        and rel.lower() != "readme.md"
    ]
    health = read_health(root, repo_name)
    findings = check_all.check_repo(root, repo_name)
    open_contract = [
        need.get("path") or need.get("need")
        for need in plan["needs"]
        if need["state"] in contract.OPEN_STATES
    ]
    return {
        "repo": plan["repo"],
        "role": role,
        "registered": bool(plan.get("registered")),
        "has_code": has_code(files, role),
        "readme": readme,
        "tests": tests,
        "test_breakdown": breakdown,
        "docs": len(docs),
        "workflows": len(workflows),
        "scheduled": scheduled,
        "hook": "hooks/pre-push-audit.sh" in files,
        "self_check": ".github/workflows/self-check.yml" in files,
        "health": health["present"],
        "health_failed": health["failed"],
        "health_error": health["error"],
        "open_contract": open_contract,
        "workflow_findings": len(findings),
        "workflow_rules": sorted({finding[2] for finding in findings}),
    }


# --- scoring ----------------------------------------------------------------


def applies_to(spec, facts):
    requirement = spec.get("applies", "all")
    if requirement == "all":
        return True
    if requirement == "active":
        return facts["role"] != "none"
    if requirement == "code":
        return facts["has_code"]
    if requirement == "workflows":
        return facts["workflows"] > 0
    if requirement == "scheduled":
        return facts["scheduled"]
    raise AchievementError("unknown applies value %r" % requirement)


def evaluate(spec, facts):
    """(earned, evidence, action) for one applicable achievement."""
    check = spec["check"]
    kind = check["type"]
    action = spec["action"]

    if kind == "readme":
        if facts["readme"]:
            return True, "README.md has a title.", ""
        return False, "README.md is missing or has no title.", action

    if kind == "contract":
        if not facts["registered"]:
            return False, "This repo is not in contract/contract.json.", "Add this repo to contract/contract.json."
        if not facts["open_contract"]:
            return True, "0 open contract file needs.", ""
        names = ", ".join(facts["open_contract"][:3])
        if len(facts["open_contract"]) > 3:
            names += ", and %d more" % (len(facts["open_contract"]) - 3)
        return (
            False,
            "%d open contract file need(s): %s." % (len(facts["open_contract"]), names),
            "Write the open contract files with `python3 scripts/contract.py render <checkout> --out out/contract`: %s." % names,
        )

    if kind == "clean-workflows":
        count = facts["workflow_findings"]
        if count == 0:
            return True, "0 findings in rules P1 to P20.", ""
        rules = ", ".join(facts["workflow_rules"])
        return (
            False,
            "%d finding(s) in rules %s." % (count, rules),
            "Fix %d workflow finding(s) from scripts/check_all.py." % count,
        )

    if kind == "hook":
        if facts["hook"]:
            return True, "hooks/pre-push-audit.sh is present.", ""
        return False, "hooks/pre-push-audit.sh is missing.", action

    if kind == "tests":
        minimum = int(check["min"])
        current = int(facts["tests"])
        evidence = "%d test(s) found; needs %d." % (current, minimum)
        if current >= minimum:
            return True, evidence, ""
        if current == 0:
            return False, evidence, "Add the first test function."
        return (
            False,
            evidence,
            "Add %d more test function(s) to reach %d (currently %d)." % (minimum - current, minimum, current),
        )

    if kind == "docs":
        minimum = int(check["min"])
        current = int(facts["docs"])
        evidence = "%d guide(s) found outside .github; needs %d." % (current, minimum)
        if current >= minimum:
            return True, evidence, ""
        return (
            False,
            evidence,
            "Add %d more Markdown guide(s) outside .github (currently %d, need %d)."
            % (minimum - current, current, minimum),
        )

    if kind == "self-heal":
        missing = []
        if not facts["self_check"]:
            missing.append(".github/workflows/self-check.yml")
        if not facts["health"]:
            missing.append("status/health.json")
        if not missing:
            return True, "self-check workflow and status/health.json are present.", ""
        return False, "Missing: %s." % ", ".join(missing), action

    if kind == "all-green":
        if not facts["health"]:
            return False, "No status/health.json.", "Add status/health.json so the repository reports its own health."
        if facts["health_error"]:
            return False, facts["health_error"], "Fix status/health.json: it must be valid JSON with a repos list."
        failed = facts["health_failed"]
        if not failed:
            return True, "0 failed workflow(s) in status/health.json.", ""
        shown = ", ".join(failed[:3])
        if len(failed) > 3:
            shown += ", and %d more" % (len(failed) - 3)
        return (
            False,
            "%d failed workflow(s): %s." % (len(failed), shown),
            "Fix %d failed workflow(s) named in status/health.json: %s." % (len(failed), shown),
        )

    raise AchievementError("unknown check type %r" % kind)


def owner_actions(contract_data, repo_name):
    """Settings in the contract that only the repository owner can change."""
    spec = contract_data["repos"].get(repo_name) or {}
    out = []
    needs = spec.get("needs") or []
    if not isinstance(needs, list):
        raise AchievementError("contract `needs` for %s must be a list" % repo_name)
    for key in needs:
        need = (contract_data.get("needs") or {}).get(key)
        if not isinstance(need, dict):
            raise AchievementError("contract need %s for %s is not an object" % (key, repo_name))
        if need.get("kind") == "setting":
            out.append({"need": key, "action": need.get("why") or "Change this in the repository settings."})
    return out


def level_for(catalog, xp, available):
    """The level for this XP, with the distance to the next level."""
    percent = (100.0 * xp / available) if available else 100.0
    levels = catalog["levels"]
    chosen = levels[0]
    for level in levels:
        if percent + 1e-9 >= level["min_percent"]:
            chosen = level
    upcoming = [level for level in levels if level["min_percent"] > percent + 1e-9]
    if upcoming:
        nxt = min(upcoming, key=lambda level: level["min_percent"])
        target = int(math.ceil(available * nxt["min_percent"] / 100.0))
        to_next = max(0, target - xp)
        next_name = nxt["name"]
    else:
        to_next = 0
        next_name = None
    return {
        "number": chosen["number"],
        "name": chosen["name"],
        "max": len(levels),
        "percent": int(percent),
        "xp_to_next": to_next,
        "next_level": next_name,
    }


def score_repo(root, repo_name, contract_data, folder, catalog):
    """The scorecard for one checkout."""
    facts = collect_facts(root, repo_name, contract_data, folder)
    rows = []
    for spec in catalog["achievements"]:
        if not applies_to(spec, facts):
            continue
        earned, evidence, action = evaluate(spec, facts)
        rows.append(
            {
                "id": spec["id"],
                "name": spec["name"],
                "xp": spec["xp"],
                "earned": bool(earned),
                "evidence": evidence,
                "action": action if not earned else "",
            }
        )
    xp = sum(row["xp"] for row in rows if row["earned"])
    available = sum(row["xp"] for row in rows)
    level = level_for(catalog, xp, available)
    locked = next((row for row in rows if not row["earned"]), None)
    owners = owner_actions(contract_data, facts["repo"])
    if locked:
        next_step = {
            "kind": "achievement",
            "id": locked["id"],
            "name": locked["name"],
            "xp": locked["xp"],
            "action": locked["action"],
        }
    elif owners:
        next_step = {"kind": "owner", "need": owners[0]["need"], "action": owners[0]["action"]}
    else:
        next_step = None
    display_facts = {
        key: facts[key]
        for key in (
            "role",
            "has_code",
            "readme",
            "tests",
            "test_breakdown",
            "docs",
            "workflows",
            "scheduled",
            "hook",
            "self_check",
            "health",
            "health_failed",
            "open_contract",
            "workflow_findings",
            "workflow_rules",
        )
    }
    return {
        "repo": facts["repo"],
        "state": "ok",
        "role": facts["role"],
        "xp": xp,
        "xp_available": available,
        "percent": level["percent"],
        "level": level,
        "earned": sum(1 for row in rows if row["earned"]),
        "available": len(rows),
        "achievements": rows,
        "next": next_step,
        "owner": owners,
        "facts": display_facts,
    }


# --- reports ----------------------------------------------------------------


def find_clone(clones, repo_name):
    """Return (path, None) for one repo checkout, or (None, reason)."""
    short = repo_name.split("/", 1)[-1]
    direct = os.path.join(clones, short)
    if os.path.isdir(os.path.join(direct, ".git")):
        return direct, None
    if os.path.isdir(clones):
        for entry in sorted(os.listdir(clones)):
            candidate = os.path.join(clones, entry)
            if entry.lower() == short.lower() and os.path.isdir(os.path.join(candidate, ".git")):
                return candidate, None
    return None, "no checkout for %s in %s" % (repo_name, clones)


def build_report(clones, contract_path=None, catalog_path=None, now=None):
    """Score every repo in the contract from a folder of checkouts."""
    contract_data = load_contract(contract_path)
    folder = contract.templates_dir(contract_path or DEFAULT_CONTRACT)
    catalog = load_catalog(catalog_path)
    now = now or dt.datetime.now(dt.timezone.utc)
    if not isinstance(now, dt.datetime):
        raise AchievementError("now must be a datetime")
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    now = now.astimezone(dt.timezone.utc)
    if not os.path.isdir(clones):
        raise AchievementError("%s is not a directory of checkouts." % clones)
    try:
        if not os.listdir(clones):
            raise AchievementError("%s has no checkout folders." % clones)
    except OSError as error:
        raise AchievementError("cannot read %s: %s" % (clones, error)) from error

    rows = []
    for repo_name in sorted(contract_data["repos"]):
        root, reason = find_clone(clones, repo_name)
        if root is None:
            rows.append(
                {
                    "repo": repo_name,
                    "state": "missing",
                    "role": (contract_data["repos"].get(repo_name) or {}).get("role"),
                    "xp": 0,
                    "xp_available": 0,
                    "percent": 0,
                    "level": None,
                    "earned": 0,
                    "available": 0,
                    "achievements": [],
                    "next": None,
                    "owner": owner_actions(contract_data, repo_name),
                    "facts": None,
                    "reason": reason,
                }
            )
            continue
        rows.append(score_repo(root, repo_name, contract_data, folder, catalog))

    checked = [row for row in rows if row["state"] == "ok"]
    xp = sum(row["xp"] for row in checked)
    available = sum(row["xp_available"] for row in checked)
    levels = {level["name"]: 0 for level in catalog["levels"]}
    for row in checked:
        levels[row["level"]["name"]] += 1
    return {
        "schema_version": SCHEMA,
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "contract": "contract/contract.json",
        "catalog": "achievements/catalog.json",
        "summary": {
            "repos_checked": len(checked),
            "repos_missing": len(rows) - len(checked),
            "xp_total": xp,
            "xp_available": available,
            "percent": int(100.0 * xp / available) if available else 100,
            "achievements_earned": sum(row["earned"] for row in checked),
            "achievements_available": sum(row["available"] for row in checked),
            "levels": levels,
        },
        "repos": rows,
    }


def cell(text):
    """Make text safe for one Markdown table cell."""
    return str(text).replace("|", "\\|").replace("\n", " ")


def next_text(row):
    step = row.get("next")
    if not step:
        return "Maxed. Keep all green."
    if step["kind"] == "achievement":
        return "**%s** (+%d XP): %s" % (step["name"], step["xp"], step["action"])
    return "**Owner:** %s" % step["action"]


def markdown_report(report, catalog):
    """The scoreboard a person reads."""
    summary = report["summary"]
    lines = [
        "# Repository achievements",
        "",
        "Calculated %s from %d checkout(s) and `contract/contract.json`."
        % (report["generated_at"], summary["repos_checked"]),
        "",
        "- Average progress: %d%% (%d of %d XP)" % (summary["percent"], summary["xp_total"], summary["xp_available"]),
        "- Achievements earned: %d of %d" % (summary["achievements_earned"], summary["achievements_available"]),
        "- Levels: " + ", ".join("%s %d" % (name, count) for name, count in summary["levels"].items()),
    ]
    missing = [row for row in report["repos"] if row["state"] != "ok"]
    if missing:
        lines.append("- Not read: " + ", ".join(row["repo"] for row in missing))
    lines += [
        "",
        "## Scoreboard",
        "",
        "| Repo | Level | XP | Progress | Earned | Next step |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    read = [row for row in report["repos"] if row["state"] == "ok"]
    read.sort(key=lambda row: (-row["percent"], -row["xp"], row["repo"]))
    for row in read:
        lines.append(
            "| %s | %d %s | %d / %d | %d%% | %d / %d | %s |"
            % (
                cell(row["repo"]),
                row["level"]["number"],
                cell(row["level"]["name"]),
                row["xp"],
                row["xp_available"],
                row["percent"],
                row["earned"],
                row["available"],
                cell(next_text(row)),
            )
        )
    for row in missing:
        lines.append(
            "| %s | not read | - | - | - | %s |"
            % (cell(row["repo"]), cell(row.get("reason") or "checkout missing"))
        )
    lines += [
        "",
        "## Achievements",
        "",
        "| Achievement | XP | Applies to | What earns it |",
        "| --- | --- | --- | --- |",
    ]
    for spec in catalog["achievements"]:
        lines.append(
            "| %s | %d | %s | %s |"
            % (cell(spec["name"]), spec["xp"], cell(APPLIES_TEXT[spec["applies"]]), cell(spec["description"]))
        )
    lines.append("")
    return "\n".join(lines)


def card_text(row):
    """A readable card for one repo, used by `calc`."""
    if row["state"] != "ok":
        return "%s is not read: %s" % (row["repo"], row.get("reason") or "checkout missing")
    level = row["level"]
    lines = [
        "%s — Level %d %s (%d%%, %d / %d XP)"
        % (row["repo"], level["number"], level["name"], row["percent"], row["xp"], row["xp_available"]),
        "Achievements: %d of %d" % (row["earned"], row["available"]),
    ]
    if level["next_level"]:
        lines.append("Next level: %s, %d XP away" % (level["next_level"], level["xp_to_next"]))
    for achievement in row["achievements"]:
        mark = "x" if achievement["earned"] else " "
        lines.append("  [%s] %s (%d XP) — %s" % (mark, achievement["name"], achievement["xp"], achievement["evidence"]))
    step = row["next"]
    if step and step["kind"] == "achievement":
        lines.append("Next step: %s (+%d XP) — %s" % (step["name"], step["xp"], step["action"]))
    elif step:
        lines.append("Next step (owner): %s" % step["action"])
    else:
        lines.append("Next step: none. All achievements are earned.")
    return "\n".join(lines)


def write_json(path, payload):
    safety.write_text_atomic(path, json.dumps(payload, indent=2) + "\n")


def write_text(path, text):
    safety.write_text_atomic(path, text)


# --- command line -----------------------------------------------------------


def cmd_calc(args):
    catalog = load_catalog(args.catalog)
    contract_data = load_contract(args.contract)
    folder = contract.templates_dir(args.contract)
    root = os.path.abspath(args.checkout)
    if not os.path.isdir(root):
        raise AchievementError("%s is not a directory." % args.checkout)
    if args.repo_name:
        name = str(args.repo_name).strip()
        if "/" in name:
            safety.validate_repo_name(name, "--repo-name")
        elif (
            not REPO_PART.fullmatch(name)
            or ".." in name
            or name in (".", "..")
            or len(name) > 100
        ):
            raise AchievementError("--repo-name must be a safe repo name")
    found = contract.find_repo(contract_data, args.repo_name or os.path.basename(os.path.normpath(root)))
    repo_name = found or args.repo_name or os.path.basename(os.path.normpath(root))
    row = score_repo(root, repo_name, contract_data, folder, catalog)
    if args.json:
        print(json.dumps(row, indent=2))
    else:
        print(card_text(row))
    return 0


def cmd_report(args):
    safety.ensure_distinct(
        [
            ("contract", args.contract),
            ("catalog", args.catalog),
            ("out", args.out),
            ("markdown", args.markdown),
            ("summary", args.summary),
        ],
        label="output",
    )
    catalog = load_catalog(args.catalog)
    report = build_report(args.clones, contract_path=args.contract, catalog_path=args.catalog)
    text = markdown_report(report, catalog)
    if args.out:
        write_json(args.out, report)
    if args.markdown:
        write_text(args.markdown, text)
    if args.summary:
        safety.append_text_atomic(args.summary, text)
    if args.markdown or args.summary:
        summary = report["summary"]
        print(
            "Scored %d repos (%d missing). Average progress %d%%; %d of %d achievements."
            % (
                summary["repos_checked"],
                summary["repos_missing"],
                summary["percent"],
                summary["achievements_earned"],
                summary["achievements_available"],
            )
        )
    else:
        print(text, end="")
    return 0


def main(argv=None):
    parser = safety.PlainArgumentParser(description="Score every repository and name its next step.")
    parser.add_argument("--catalog", default=DEFAULT_CATALOG, help="path to achievements/catalog.json")
    parser.add_argument("--contract", default=DEFAULT_CONTRACT, help="path to contract.json")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_sub(name, **kwargs):
        return sub.add_parser(name, **kwargs)

    calc = add_sub("calc", help="score one checkout")
    calc.add_argument("checkout")
    calc.add_argument("--repo-name", default="")
    calc.add_argument("--json", action="store_true")
    calc.set_defaults(func=cmd_calc)

    report = add_sub("report", help="score every repo in the contract")
    report.add_argument("clones", help="folder of checkouts, one directory per repo")
    report.add_argument(
        "--contract",
        default=argparse.SUPPRESS,
        help="path to contract.json (default: %s)" % DEFAULT_CONTRACT,
    )
    report.add_argument("--out", default=DEFAULT_OUT, help="JSON score file")
    report.add_argument("--markdown", default="", help="Markdown scoreboard file")
    report.add_argument("--summary", default="", help="append the scoreboard to this file")
    report.set_defaults(func=cmd_report)

    try:
        args = parser.parse_args(argv)
    except ValueError as error:
        print("Error: %s" % safety.one_line(error), file=sys.stderr)
        return 1
    try:
        return args.func(args)
    except (AchievementError, contract.ContractError, ValueError, OSError) as error:
        print("Error: %s" % safety.one_line(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
