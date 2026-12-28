#!/usr/bin/env python3
"""Repository Organizer core rules for a plain folder of files (P90, P91).

This module reads no network. It holds the rules that work from files alone
and the one plain report shape that every host adapter uses.

From a folder of files, the core reports:

- a missing or very thin README;
- a missing issue template or pull request template;
- top-level files that have no clear place;
- a missing plain "how to run this" section in the README.

The host adapters in `organizer_hosts.py` add their own facts (labels,
issues, branches) and call `build_report_lines` so the report shape and the
plain lines are the same for every host.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import os
import re

MIN_README_CHARS = 80
README_NAMES = ("readme.md", "readme.rst", "readme.txt", "readme", "readme.markdown")
TEMPLATE_PATHS = {
    "issue template": (".github/ISSUE_TEMPLATE", ".github/ISSUE_TEMPLATE.md"),
    "pull request template": (
        ".github/PULL_REQUEST_TEMPLATE.md",
        ".github/pull_request_template.md",
        "PULL_REQUEST_TEMPLATE.md",
        "pull_request_template.md",
    ),
}
TEMPLATE_PATHS_GITHUB = {
    "issue template": (".github/ISSUE_TEMPLATE", ".github/ISSUE_TEMPLATE.md"),
    "pull request template": (
        ".github/PULL_REQUEST_TEMPLATE.md",
        ".github/pull_request_template.md",
    ),
}
RUN_SECTION_WORDS = (
    "run",
    "install",
    "usage",
    "setup",
    "getting started",
    "quick start",
    "how to",
)
CLEAR_TOP_LEVEL_PREFIXES = (
    "readme",
    "license",
    "licence",
    "copying",
    "notice",
    "changelog",
    "contributing",
    "code_of_conduct",
    "security",
    "authors",
    "governance",
    "todo",
    "checklist",
    "version",
)
CLEAR_TOP_LEVEL_NAMES = {
    "agents.md",
    ".dockerignore",
    ".editorconfig",
    ".env.example",
    ".gitattributes",
    ".gitignore",
    ".nvmrc",
    ".pre-commit-config.yaml",
    ".pre-push-audit.conf.example",
    ".python-version",
    ".ruby-version",
    ".tool-versions",
    "build.gradle",
    "build.gradle.kts",
    "cargo.lock",
    "cargo.toml",
    "ci-audit.yml",
    "composer.json",
    "composer.lock",
    "compose.yaml",
    "compose.yml",
    "docker-compose.yaml",
    "docker-compose.yml",
    "dockerfile",
    "gemfile",
    "gemfile.lock",
    "gnumakefile",
    "go.mod",
    "go.sum",
    "install.sh",
    "justfile",
    "makefile",
    "package-lock.json",
    "package.json",
    "pnpm-lock.yaml",
    "pom.xml",
    "procfile",
    "pyproject.toml",
    "requirements-dev.txt",
    "requirements.txt",
    "settings.gradle",
    "setup.cfg",
    "setup.py",
    "tsconfig.json",
    "yarn.lock",
}
MAX_README_BYTES = 200000


class OrganizerError(Exception):
    """Bad settings, a bad report input, or a failed host read."""


def readme_state(text):
    """Return 'missing', 'thin' or 'ok' for README text."""
    if text is None:
        return "missing"
    if len(text.strip()) < MIN_README_CHARS:
        return "thin"
    return "ok"


def readme_has_run_section(text):
    """True when the README has a heading that says how to run this."""
    if not text:
        return False
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("#"):
            continue
        heading = stripped.lower()
        if any(word in heading for word in RUN_SECTION_WORDS):
            return True
    return False


def unclear_top_level(names):
    """Return sorted top-level file names that have no clear place."""
    unclear = []
    for name in names:
        lower = name.lower()
        if lower in CLEAR_TOP_LEVEL_NAMES:
            continue
        if any(lower.startswith(prefix) for prefix in CLEAR_TOP_LEVEL_PREFIXES):
            continue
        unclear.append(name)
    return sorted(unclear)


def template_missing(issue_present, pull_request_present):
    """Return the plain label for each missing template."""
    missing = []
    if not issue_present:
        missing.append("issue template")
    if not pull_request_present:
        missing.append("pull request template")
    return missing


def path_is_template(path):
    """True when one template path exists and holds a file or files."""
    if os.path.isfile(path):
        return True
    if os.path.isdir(path):
        for _base, _dirs, files in os.walk(path):
            if files:
                return True
    return False


def _read_text(path):
    try:
        with open(path, "rb") as handle:
            data = handle.read(MAX_README_BYTES)
    except OSError:
        return None
    return data.decode("utf-8", "replace")


def read_folder_facts(folder):
    """Read file facts from one plain folder. No network calls."""
    if not os.path.isdir(folder):
        raise OrganizerError("folder %s does not exist or is not a folder." % folder)
    try:
        names = os.listdir(folder)
    except OSError as error:
        raise OrganizerError("cannot list folder %s: %s." % (folder, error)) from error
    by_lower = {name.lower(): name for name in names}
    readme_text = None
    for candidate in README_NAMES:
        actual = by_lower.get(candidate)
        if actual is None:
            continue
        path = os.path.join(folder, actual)
        if os.path.isfile(path):
            readme_text = _read_text(path)
            break
    issue_present = any(
        path_is_template(os.path.join(folder, rel))
        for rel in TEMPLATE_PATHS["issue template"]
    )
    pr_present = any(
        path_is_template(os.path.join(folder, rel))
        for rel in TEMPLATE_PATHS["pull request template"]
    )
    top_files = [
        name for name in names if os.path.isfile(os.path.join(folder, name))
    ]
    return {
        "labels": [],
        "apply_labels": False,
        "unlabeled": [],
        "quiet_issues": [],
        "quiet_branches": [],
        "templates_missing": template_missing(issue_present, pr_present),
        "readme_state": readme_state(readme_text),
        "how_to_run": readme_has_run_section(readme_text),
        "top_level_unclear": unclear_top_level(top_files),
    }


REPORT_LABELS = (
    "bug",
    "enhancement",
    "documentation",
    "question",
    "help wanted",
    "good first issue",
)


def _labels_to_add(facts):
    if not facts.get("apply_labels", True):
        return []
    existing = {name.lower() for name in facts["labels"]}
    return [
        label for label in REPORT_LABELS if label.lower() not in existing
    ]


def count_findings(facts):
    """Count the findings shown in one repository report."""
    total = len(_labels_to_add(facts))
    total += len(facts["unlabeled"])
    total += len(facts["quiet_issues"])
    total += len(facts["quiet_branches"])
    total += len(facts["templates_missing"])
    total += len(facts["top_level_unclear"])
    if facts["readme_state"] != "ok":
        total += 1
    if not facts["how_to_run"]:
        total += 1
    return total


def unlabeled_issue_entries(facts):
    """Return the structured issue entries for the JSON report."""
    entries = []
    for item in facts.get("unlabeled") or []:
        if isinstance(item, dict):
            entries.append(
                {
                    "number": item.get("number"),
                    "title": item.get("title") or None,
                    "url": item.get("url") or "",
                }
            )
        elif isinstance(item, int) and not isinstance(item, bool):
            entries.append({"number": item, "title": None, "url": ""})
    return entries


def _unlabeled_line(items):
    parts = []
    for item in items:
        if isinstance(item, dict):
            number = item.get("number")
            title = item.get("title") or ""
            url = item.get("url") or ""
        else:
            number = item
            title = ""
            url = ""
        text = "#%d" % number
        if title:
            text += ' "%s"' % title
        else:
            text += " (title was not read)"
        if url:
            text += " - [open issue #%d](%s)" % (number, url)
        parts.append(text)
    return ", ".join(parts) or "none"


def build_report_lines(repo, facts, host):
    """Return the plain report lines for one repository that is on."""
    add_labels = _labels_to_add(facts)
    unlabeled = _unlabeled_line(facts["unlabeled"])
    quiet_issues = "; ".join(
        '#%d "%s" last updated %s (%d days)'
        % (item["number"], item["title"], item["updated"], item["days"])
        for item in facts["quiet_issues"]
    ) or "none"
    quiet_branches = "; ".join(
        "%s last commit %s (%d days)"
        % (item["name"], item["committed"], item["days"])
        for item in facts["quiet_branches"]
    ) or "none"
    missing_templates = ", ".join(facts["templates_missing"]) or "none"
    state = facts["readme_state"]
    if state == "missing":
        readme = "yes (no README found)"
    elif state == "thin":
        readme = "yes (README does not say what it does and how to run it)"
    else:
        readme = "no"
    how_to_run = "present" if facts["how_to_run"] else "missing"
    unclear = ", ".join(facts["top_level_unclear"]) or "none"
    return [
        "%s: on - dry run report; no changes written." % repo,
        "  host: %s" % host,
        "  labels to add: %s" % (", ".join(add_labels) or "none"),
        "  issues with no label: %s" % unlabeled,
        "  quiet issues (30 days or more): %s" % quiet_issues,
        "  quiet branches (30 days or more): %s" % quiet_branches,
        "  missing templates: %s" % missing_templates,
        "  missing plain README: %s" % readme,
        "  README how to run section: %s" % how_to_run,
        "  top-level files with no clear place: %s" % unclear,
    ]


RULE_LABEL = "label to add"
RULE_UNLABELED_ISSUE = "issue with no label"
RULE_QUIET_ISSUE = "quiet issue"
RULE_QUIET_BRANCH = "quiet branch"
RULE_MISSING_TEMPLATE = "missing template"
RULE_README = "missing plain README"
RULE_HOW_TO_RUN = "missing README how to run section"
RULE_TOP_LEVEL = "top-level file with no clear place"
RULE_NOT_LISTED = "not listed for the organizer"
NOT_LISTED_RE = re.compile(
    r"^([^:]+): not listed for the organizer; add an entry to the organizer settings\.$"
)


def _list_items(value):
    if value == "none" or not value:
        return []
    return [part.strip() for part in value.split(", ") if part.strip()]


def _finding(repository, rule, target):
    return {"repository": repository, "rule": rule, "target": target}


def finding_items(repository, lines):
    """Return the findings in one repository report, by rule and target.

    A finding is identified by the repository, the rule and the thing the
    rule flags (issue number, file path, label or branch name). Line position
    is never part of the key.
    """
    items = []
    for line in lines:
        text = line.strip()
        if text.startswith("issues with no label: "):
            value = text[len("issues with no label: "):]
            if value != "none":
                for part in re.split(r", (?=#\d+(?: |$))", value):
                    match = re.match(r"#(\d+)(?=\s|$)", part)
                    if match:
                        items.append(
                            _finding(
                                repository,
                                RULE_UNLABELED_ISSUE,
                                "#" + match.group(1),
                            )
                        )
            continue
        for prefix, rule in (
            ("labels to add: ", RULE_LABEL),
            ("missing templates: ", RULE_MISSING_TEMPLATE),
            ("top-level files with no clear place: ", RULE_TOP_LEVEL),
        ):
            if text.startswith(prefix):
                for target in _list_items(text[len(prefix):]):
                    items.append(_finding(repository, rule, target))
                break
        else:
            prefix = "quiet issues (30 days or more): "
            if text.startswith(prefix):
                value = text[len(prefix):]
                for number in re.findall(r"(?:^|; )#(\d+) ", value):
                    items.append(_finding(repository, RULE_QUIET_ISSUE, "#" + number))
                continue
            prefix = "quiet branches (30 days or more): "
            if text.startswith(prefix):
                value = text[len(prefix):]
                if value != "none":
                    for part in value.split("; "):
                        name = part.rsplit(" last commit ", 1)[0]
                        if name:
                            items.append(_finding(repository, RULE_QUIET_BRANCH, name))
                continue
            prefix = "missing plain README: "
            if text.startswith(prefix):
                if text[len(prefix):].startswith("yes"):
                    items.append(_finding(repository, RULE_README, "README"))
                continue
            prefix = "README how to run section: "
            if text.startswith(prefix):
                if text[len(prefix):] == "missing":
                    items.append(_finding(repository, RULE_HOW_TO_RUN, "README"))
                continue
    return items


def guard_finding_items(guard_lines):
    """Return one finding for each watched repository not listed in settings."""
    items = []
    for line in guard_lines:
        match = NOT_LISTED_RE.match(line.strip())
        if match:
            items.append(_finding(match.group(1), RULE_NOT_LISTED, match.group(1)))
    return items


def finding_key(item):
    """Return the match key for one finding: repository, rule and target."""
    return (item["repository"], item["rule"], item["target"])


def compare_findings(earlier, current):
    """Compare two finding lists by repository, rule and target.

    Return a dict with the new findings, the fixed findings and the findings
    still open. Every list is sorted so the report text is stable.
    """
    earlier_by_key = {finding_key(item): item for item in earlier}
    current_by_key = {finding_key(item): item for item in current}
    new_items = [
        current_by_key[key] for key in current_by_key if key not in earlier_by_key
    ]
    fixed_items = [
        earlier_by_key[key] for key in earlier_by_key if key not in current_by_key
    ]
    still_open = [current_by_key[key] for key in current_by_key if key in earlier_by_key]
    order = finding_key
    return {
        "new": sorted(new_items, key=order),
        "fixed": sorted(fixed_items, key=order),
        "still_open": sorted(still_open, key=order),
    }
