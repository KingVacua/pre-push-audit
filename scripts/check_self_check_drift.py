#!/usr/bin/env python3
"""Catch a self-check workflow that is not what its template renders.

Usage:
    python3 scripts/check_self_check_drift.py <repo-root> --canonical <path> [--repo-name owner/name] [--contract <path>]

The rule is P22. A repository that has the self-check script at
`.github/self-check/self_check.py`, the self-check workflow, or the contract
`self-check` need is checked. A second copy at `scripts/self_check.py` is also
checked when the repository is a self-check repository, as this repository is;
an app script named `scripts/self_check.py` in a repository without the
workflow, the local template or the contract need is skipped (K-40). A checked
repository must have `.github/workflows/self-check.yml` equal to what
`workflow_text(cron, keepalive_cron)` renders from the two cron lines in that
workflow. Each copy must also match the canonical `scripts/self_check.py` in
KingVacua/pre-push-audit, byte for byte, so a stale copy cannot pass. A
repository with the self-check must also hold
`.github/self-check/heal_missed_schedules.py`, byte for byte equal to the
canonical `scripts/heal_missed_schedules.py` beside the canonical self-check
script. The repo contract marks repositories with the `self-check` need; for
these repositories a missing template is a P22 finding. A repository without a
template and without that need is skipped, so optional repos still report drift
only. The contract is read from `--contract` when given, or from the sibling
`contract/contract.json` beside the canonical script when that file exists.

When the template is missing its render function, cannot be loaded, the workflow
is missing or the workflow does not hold two cron lines, the rule prints a P22
finding for that file. A repository with a template never passes in silence.

When the canonical copy is missing, cannot be read or was not given, the rule
prints a P22 finding for that path. A wrong path must fail the run instead of
letting every repo pass.

When the check itself fails, it prints a P22 finding too and the traceback to
stderr, because a run that fails must never look clean.

Exit 1 when a template does not render the workflow, a file is missing or
unusable, or the check itself fails, 0 otherwise.
"""

import argparse
import importlib.util
import json
import os
import re
import sys
import traceback

MAX_INPUT_BYTES = 1024 * 1024


def short_text(value, limit=160):
    text = " ".join(str("" if value is None else value).split())
    if len(text) > limit:
        text = text[: max(0, limit - 3)].rstrip() + "..."
    return text


class PlainArgumentParser(argparse.ArgumentParser):
    """Argument parser whose errors become one plain Error line."""

    def error(self, message):
        raise ValueError(short_text(message, 240))
WORKFLOW = os.path.join(".github", "workflows", "self-check.yml")
TEMPLATES = (
    os.path.join(".github", "self-check", "self_check.py"),
    os.path.join("scripts", "self_check.py"),
)
CANONICAL = os.path.join("scripts", "self_check.py")
HEAL = os.path.join(".github", "self-check", "heal_missed_schedules.py")
HEAL_SCRIPTS = os.path.join("scripts", "heal_missed_schedules.py")
SOURCE = "KingVacua/pre-push-audit"
CONTRACT = os.path.join("contract", "contract.json")
SELF_CHECK_NEED = "self-check"
CRON = re.compile(r"^\s+- cron: '([^']+)'$", re.MULTILINE)


def _inside(root, path):
    try:
        return os.path.commonpath([os.path.realpath(root), os.path.realpath(path)]) == os.path.realpath(root)
    except ValueError:
        return False


def _read_bytes(path, root=None):
    """Read one file safely; raise ValueError or FileNotFoundError with plain text."""
    if not os.path.lexists(path):
        raise FileNotFoundError(path)
    if root is not None and not _inside(root, path):
        raise ValueError("resolves outside the repository")
    if not os.path.isfile(path):
        raise ValueError("cannot be read (not a regular file)")
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_INPUT_BYTES + 1)
    except OSError as error:
        raise ValueError("cannot be read (%s)" % (error.strerror or error))
    if len(raw) > MAX_INPUT_BYTES:
        raise ValueError("is larger than the %d-byte size limit" % MAX_INPUT_BYTES)
    return raw


def _read_text(path, root=None):
    raw = _read_bytes(path, root)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("is not valid UTF-8 text")


def first_different_line(mine, theirs):
    """Return the 1-based number of the first line that differs."""
    separator = b"\n" if isinstance(mine, bytes) else "\n"
    mine_lines = mine.split(separator)
    theirs_lines = theirs.split(separator)
    line = 1
    for left, right in zip(mine_lines, theirs_lines):
        if left != right:
            break
        line += 1
    return min(line, len(mine_lines), len(theirs_lines))


def label_of(rel, repo_name):
    """The output path of one file inside a repo checkout."""
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def finding(rel, line, message, repo_name):
    """One finding line in the format the checker uses."""
    return "%s:%d: P22 %s" % (label_of(rel, repo_name), int(line), message)


def unusable(reason, path):
    """Return one finding that says the canonical copy cannot be used."""
    label = path or "canonical copy"
    message = (
        "P22 %s. The template copies cannot be compared with the canonical file. "
        "Point --canonical at %s in %s." % (reason, CANONICAL.replace(os.sep, "/"), SOURCE)
    )
    return "%s:1: %s" % (label, message)


def unusable_contract(reason, path):
    """Return one finding that says the repo contract cannot be used."""
    label = path or CONTRACT.replace(os.sep, "/")
    message = (
        "P22 %s. The self-check requirements cannot be read from the repo contract. "
        "Fix %s or point --contract at a valid contract." % (reason, CONTRACT.replace(os.sep, "/"))
    )
    return "%s:1: %s" % (label, message)


def contract_requires_self_check(contract_path, repo_name):
    """True when the contract marks this repository with the self-check need."""
    try:
        text = _read_text(contract_path)
    except FileNotFoundError:
        raise FileNotFoundError(contract_path)
    except ValueError as error:
        if str(error).startswith("is not valid UTF-8"):
            raise ValueError("%s is not valid UTF-8 text" % contract_path)
        raise ValueError("%s %s" % (contract_path, error))
    if not text.strip():
        raise ValueError("%s is empty" % contract_path)
    try:
        data = json.loads(text)
    except ValueError as error:
        raise ValueError("%s is not JSON (%s)" % (contract_path, error))
    if not isinstance(data, dict):
        raise ValueError("%s must be a JSON object" % contract_path)
    repos = data.get("repos")
    if not isinstance(repos, dict):
        raise ValueError("repos must be an object")
    for name, spec in repos.items():
        if not isinstance(name, str):
            raise ValueError("repo names must be text")
        if spec is not None and not isinstance(spec, dict):
            raise ValueError("repo spec for %s must be an object" % short_text(name, 80))
        needs = spec.get("needs") if isinstance(spec, dict) else None
        if needs is not None and (
            not isinstance(needs, list) or any(not isinstance(item, str) for item in needs)
        ):
            raise ValueError("needs for %s must be a list of text" % short_text(name, 80))
    if not repo_name:
        return False
    wanted = repo_name.lower()
    matches = [name for name in repos if name.lower() == wanted]
    if not matches:
        matches = [
            name
            for name in repos
            if name.lower().rsplit("/", 1)[-1] == wanted.rsplit("/", 1)[-1]
        ]
    if len(matches) != 1:
        return False
    spec = repos[matches[0]]
    return isinstance(spec, dict) and SELF_CHECK_NEED in (spec.get("needs") or [])


def unusable_heal(reason, path):
    """Return one finding that says the canonical heal file cannot be used."""
    label = path or "canonical heal copy"
    message = (
        "P22 %s. The heal script copies cannot be compared with the canonical heal file. "
        "Point --canonical at %s in %s; its sibling %s is the canonical heal script."
        % (reason, CANONICAL.replace(os.sep, "/"), SOURCE, HEAL_SCRIPTS.replace(os.sep, "/"))
    )
    return "%s:1: %s" % (label, message)


def failed(error):
    """Return one finding that says the check itself failed.

    A run that stops with an error must print a finding, so the nightly run
    fails instead of showing the same output as a clean run.
    """
    message = (
        "P22 the check itself failed (%s: %s). A run that fails is not a clean run. "
        "Read the log and fix scripts/check_self_check_drift.py." % (type(error).__name__, error)
    )
    return "checker:1: %s" % message


def _sorted(findings):
    unique, seen = [], set()
    for line in findings:
        if line not in seen:
            seen.add(line)
            unique.append(line)
    unique.sort()
    return unique


def load_template(root, rel):
    """Import one self-check template and return its module."""
    path = os.path.join(root, rel)
    try:
        _read_bytes(path, root)
    except (FileNotFoundError, ValueError) as error:
        raise ImportError("cannot load %s (%s)" % (label_of(rel, ""), error))
    name = "self_check_template_" + re.sub(r"\W", "_", rel)
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError("cannot load %s" % label_of(rel, ""))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check(root, canonical, repo_name="", contract=None):
    """Return a list of finding lines in the format the checker uses."""
    canon_findings = []
    canon = None
    if not canonical:
        canon_findings.append(unusable("no canonical copy was given", None))
    else:
        try:
            canon = _read_bytes(canonical)
        except FileNotFoundError:
            canon_findings.append(unusable("%s does not exist" % canonical, canonical))
        except ValueError as error:
            canon_findings.append(unusable("%s %s" % (canonical, error), canonical))
        if canon is not None and not canon:
            canon_findings.append(unusable("%s is empty" % canonical, canonical))
            canon = None

    contract_path = contract
    if contract_path is None and canonical:
        candidate = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(canonical))),
            CONTRACT,
        )
        if os.path.isfile(candidate):
            contract_path = candidate
    required = False
    if contract_path:
        try:
            required = contract_requires_self_check(contract_path, repo_name)
        except FileNotFoundError:
            canon_findings.append(unusable_contract("%s does not exist" % contract_path, contract_path))
        except json.JSONDecodeError as error:
            canon_findings.append(unusable_contract("%s is not JSON (%s)" % (contract_path, error), contract_path))
        except OSError as error:
            canon_findings.append(
                unusable_contract(
                    "%s cannot be read (%s)" % (contract_path, error.strerror or error), contract_path
                )
            )
        except (ValueError, TypeError) as error:
            canon_findings.append(unusable_contract(str(error), contract_path))

    workflow_path = os.path.join(root, WORKFLOW)
    has_workflow = os.path.lexists(workflow_path)
    has_local_template = os.path.lexists(os.path.join(root, TEMPLATES[0]))
    if not has_local_template and required:
        canon_findings.append(
            finding(
                TEMPLATES[0],
                1,
                "%s is missing. The repo contract marks this repository with the "
                "%s need. Copy %s from %s into it."
                % (
                    label_of(TEMPLATES[0], ""),
                    SELF_CHECK_NEED,
                    CANONICAL.replace(os.sep, "/"),
                    SOURCE,
                ),
                repo_name,
            )
        )

    # A repository without the self-check workflow, the local template or the
    # contract need is not a self-check repository. Its scripts/self_check.py
    # can be an app script with the same name, so leave it alone (K-40).
    if not (required or has_workflow or has_local_template):
        return _sorted(canon_findings)

    templates = [rel for rel in TEMPLATES if os.path.lexists(os.path.join(root, rel))]
    if not templates:
        return _sorted(canon_findings)

    heal_canon = None
    if canon is not None:
        canonical_heal = os.path.join(
            os.path.dirname(os.path.abspath(canonical)), os.path.basename(HEAL_SCRIPTS)
        )
        try:
            heal_canon = _read_bytes(canonical_heal)
        except FileNotFoundError:
            canon_findings.append(unusable_heal("%s does not exist" % canonical_heal, canonical_heal))
        except ValueError as error:
            canon_findings.append(
                unusable_heal("%s %s" % (canonical_heal, error), canonical_heal)
            )
        if heal_canon is not None and not heal_canon:
            canon_findings.append(unusable_heal("%s is empty" % canonical_heal, canonical_heal))
            heal_canon = None

    heal_copies = [HEAL]
    if os.path.lexists(os.path.join(root, HEAL_SCRIPTS)):
        heal_copies.append(HEAL_SCRIPTS)
    if heal_canon is not None:
        for rel in heal_copies:
            heal_label = label_of(rel, "")
            path = os.path.join(root, rel)
            if not os.path.lexists(path):
                canon_findings.append(
                    finding(
                        rel,
                        1,
                        "%s is missing. Copy %s from %s into it."
                        % (heal_label, HEAL_SCRIPTS.replace(os.sep, "/"), SOURCE),
                        repo_name,
                    )
                )
                continue
            try:
                mine_heal = _read_bytes(path, root)
            except (FileNotFoundError, ValueError) as error:
                canon_findings.append(
                    finding(
                        rel,
                        1,
                        "%s cannot be read (%s). The heal script copy cannot be compared "
                        "with the canonical file." % (heal_label, error),
                        repo_name,
                    )
                )
                continue
            if mine_heal != heal_canon:
                canon_findings.append(
                    finding(
                        rel,
                        first_different_line(mine_heal, heal_canon),
                        "%s differs from the canonical heal script (%d bytes here, %d bytes there). "
                        "Copy %s from %s over it."
                        % (
                            heal_label,
                            len(mine_heal),
                            len(heal_canon),
                            HEAL_SCRIPTS.replace(os.sep, "/"),
                            SOURCE,
                        ),
                        repo_name,
                    )
                )

    if not has_workflow:
        return _sorted(canon_findings + [
            finding(
                WORKFLOW,
                1,
                "the repository has %s but no %s. Render the workflow from the template "
                "and commit it." % (", ".join(label_of(rel, "") for rel in templates), label_of(WORKFLOW, "")),
                repo_name,
            )
        ])
    try:
        committed = _read_text(workflow_path, root)
    except (FileNotFoundError, ValueError) as error:
        return _sorted(canon_findings + [
            finding(
                WORKFLOW,
                1,
                "%s cannot be read (%s). The template render cannot be checked."
                % (label_of(WORKFLOW, ""), error),
                repo_name,
            )
        ])

    crons = CRON.findall(committed)
    if len(crons) != 2:
        return _sorted(canon_findings + [
            finding(
                WORKFLOW,
                1,
                "%s must hold two cron lines, one for the self-check and one for the keepalive, "
                "and it holds %d. Render the workflow from the template." % (label_of(WORKFLOW, ""), len(crons)),
                repo_name,
            )
        ])

    out = list(canon_findings)
    for rel in templates:
        template_label = label_of(rel, "")
        try:
            mine = _read_bytes(os.path.join(root, rel), root)
        except (FileNotFoundError, ValueError) as error:
            out.append(
                finding(
                    rel,
                    1,
                    "%s cannot be read (%s). The template copy cannot be compared with "
                    "the canonical file." % (template_label, error),
                    repo_name,
                )
            )
            continue
        if canon is not None and mine != canon:
            out.append(
                finding(
                    rel,
                    first_different_line(mine, canon),
                    "%s differs from the canonical copy (%d bytes here, %d bytes there). "
                    "Copy %s from %s over it."
                    % (
                        template_label,
                        len(mine),
                        len(canon),
                        CANONICAL.replace(os.sep, "/"),
                        SOURCE,
                    ),
                    repo_name,
                )
            )
        try:
            module = load_template(root, rel)
            render = getattr(module, "workflow_text", None)
            if not callable(render):
                raise AttributeError("workflow_text is missing")
            rendered = render(crons[0], crons[1])
            if not isinstance(rendered, str):
                raise TypeError("workflow_text returned %s, not text" % type(rendered).__name__)
        except Exception as error:  # noqa: BLE001 - one bad template must be a finding
            out.append(
                finding(
                    rel,
                    1,
                    "%s cannot render %s (%s: %s). Fix the template or its render function."
                    % (template_label, label_of(WORKFLOW, ""), type(error).__name__, error),
                    repo_name,
                )
            )
            continue

        if rendered == committed:
            continue
        line = first_different_line(committed, rendered)
        out.append(
            finding(
                WORKFLOW,
                line,
                "%s does not render this workflow (first difference at line %d, %d bytes here, "
                "%d bytes rendered). Render %s from the template and commit the result."
                % (
                    template_label,
                    line,
                    len(committed.encode("utf-8")),
                    len(rendered.encode("utf-8")),
                    label_of(WORKFLOW, ""),
                ),
                repo_name,
            )
        )
    return _sorted(out)


def main(argv=None):
    parser = PlainArgumentParser(
        description="Catch a self-check workflow that drifted from its template."
    )
    parser.add_argument("root", help="root of the repository to check")
    parser.add_argument(
        "--canonical", required=True, help="path to the canonical %s" % CANONICAL.replace(os.sep, "/")
    )
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    parser.add_argument(
        "--contract",
        default=None,
        help="path to the repo contract with the self-check need (default: beside the canonical script)",
    )
    try:
        args = parser.parse_args(argv)
    except ValueError as error:
        print("Error: %s" % short_text(error, 240), file=sys.stderr)
        return 1

    if not os.path.isdir(args.root):
        print("Error: %s: is not a directory" % args.root, file=sys.stderr)
        return 1
    try:
        findings = check(args.root, args.canonical, args.repo_name, args.contract)
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        traceback.print_exc()
        findings = [failed(error)]
    for finding_line in findings:
        print(finding_line)
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
