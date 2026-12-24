#!/usr/bin/env python3
"""One-time README sync for the Repository Organizer hosts PR branch (temporary)."""

import hashlib
import os

OLD = """| `scripts/repo_organizer.py` | Repository Organizer switch and dry-run report \u2014 reads `config/organizer.json` with one master switch and one switch per repository, off by default; prints one off line for a repository that is off, and for a repository that is on prints the labels it would add, issues with no label, issues and branches quiet for 30 days or more, missing templates and a missing plain README; `--dry-run` prints the report and writes nothing anywhere (P90) |
| `config/organizer.json` | Repository Organizer settings \u2014 master `enabled` switch and one `enabled` switch per repository, all `false` by default; a missing file means off for every repository |"""
NEW = """| `scripts/repo_organizer.py` | Repository Organizer switch and dry-run report \u2014 reads `config/organizer.json` with one master switch, one switch per repository and one `host` per repository (`github` by default, or `folder` with a `path`); prints one off line for a repository that is off, and for a repository that is on prints the host it read, the labels it would add, issues with no label, issues and branches quiet for 30 days or more, missing templates, a missing or very thin README, the README how-to-run section and top-level files with no clear place; prints one plain line for a watched GitHub repository with no settings entry; `--dry-run` prints the report and writes nothing anywhere (P90, P91) |
| `scripts/organizer_core.py` | Repository Organizer core rules \u2014 read a plain folder of files with no network calls and build the one plain report shape that every host uses (P90, P91) |
| `scripts/organizer_hosts.py` | Repository Organizer host adapters \u2014 `folder` for a path on disk and `github` for the GitHub API with GET requests only; a GitLab or Bitbucket adapter is the next host to add (P90, P91) |
| `config/organizer.json` | Repository Organizer settings \u2014 master `enabled` switch, one `enabled` switch per repository and one `host` per repository (`github` by default, or `folder` with a `path`), all `false` by default; a missing file means off for every repository |"""
EXPECTED = {
    "README.md": "1f0832de26214aa9c03e56f0d98615b6f0a866be1bedc31df3dca54d43b84bcb",
    "config/organizer.json": "35732d5a62a435854323f50531f959fe60eac7394b72ee1af6b0bb9c9160f317",
    "docs/REPOSITORY-ORGANIZER.md": "7a3015f5f114c7232b05ba85c270f264057bbc36898ca699bb8587c4e7269f8a",
    "scripts/organizer_core.py": "91c50c22a56585f4b0d4c8c660e01f00c9328d17ab45a70ae3fecde1907af323",
    "scripts/organizer_hosts.py": "f1053ee7adf9cc857c75117fc70c086656f8407e030814d001a421b128b50289",
    "scripts/repo_organizer.py": "1d6eb1ef5a90a31283fc6d49b29468d1aedbfac0d18f4bb6a430b986cb18c8d4",
    "tests/test_repo_organizer_hosts.py": "bf763dc103944b3ae33b604abf7d49b5ab67e133abb33e0a706bdd0b049657eb",
}


def main():
    if not os.path.isfile(".github/workflows/organizer-readme-sync.yml"):
        raise SystemExit("run from the PR branch checkout")
    with open("README.md", encoding="utf-8") as handle:
        text = handle.read()
    if NEW in text or OLD not in text:
        raise SystemExit("README does not have the old organizer rows exactly once")
    with open("README.md", "w", encoding="utf-8", newline="") as handle:
        handle.write(text.replace(OLD, NEW, 1))
    for rel, expected in EXPECTED.items():
        if not os.path.isfile(rel):
            raise SystemExit("missing file %s" % rel)
        with open(rel, "rb") as handle:
            actual = hashlib.sha256(handle.read()).hexdigest()
        if actual != expected:
            raise SystemExit("%s: sha256 %s != expected %s" % (rel, actual, expected))
    for temp in ("scripts/_organizer_readme_sync.py", ".github/workflows/organizer-readme-sync.yml"):
        if os.path.exists(temp):
            os.remove(temp)
    print("SYNC_OK")


if __name__ == "__main__":
    main()
