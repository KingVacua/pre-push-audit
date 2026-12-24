#!/usr/bin/env python3
"""One-time README sync for the Repository Organizer PR branch (temporary)."""

import hashlib
import os

LINK = (
    "The service also has a Repository Organizer with a master switch and one switch per repository, "
    "off by default. See [docs/REPOSITORY-ORGANIZER.md](docs/REPOSITORY-ORGANIZER.md) for what it does "
    "and how to turn it on and off."
)
ROWS = [
    "| `scripts/repo_organizer.py` | Repository Organizer switch and dry-run report \u2014 reads `config/organizer.json` with one master switch and one switch per repository, off by default; prints one off line for a repository that is off, and for a repository that is on prints the labels it would add, issues with no label, issues and branches quiet for 30 days or more, missing templates and a missing plain README; `--dry-run` prints the report and writes nothing anywhere (P90) |",
    "| `config/organizer.json` | Repository Organizer settings \u2014 master `enabled` switch and one `enabled` switch per repository, all `false` by default; a missing file means off for every repository |",
    "| `docs/REPOSITORY-ORGANIZER.md` | Repository Organizer guide in plain words: what the organizer does, the master and per-repository switches, and how to run the dry run |",
]
EXPECTED = {
    "README.md": "3dc447d96ac9fbba797a806e82d914b5d0de88851d6e167f414b29c6a998a947",
    "config/organizer.json": "1a61227260dff8fb7396d7715919dea4dde783423c5e699b20aa9c436d1eab70",
    "docs/REPOSITORY-ORGANIZER.md": "69be3d6ea7bf3a38993f945369b3d3eebb66a71092b7efd4849c7b6ae324523a",
    "scripts/repo_organizer.py": "d76da90d7b5e324ccc8becb5ea8f15a06d8127dc579abe0192649cebfaa6d00d",
    "tests/test_repo_organizer.py": "28b80c22720f1b9a50bc7fc700020e81fe50c106c9813da1cb55eed010983ab4",
}


def main():
    if not os.path.isfile(".github/workflows/organizer-readme-sync.yml"):
        raise SystemExit("run from the PR branch checkout")
    with open("README.md", encoding="utf-8") as handle:
        text = handle.read()
    if LINK in text:
        raise SystemExit("README already has the organizer link")
    lines = text.splitlines(keepends=True)
    link_at = next(
        index for index, line in enumerate(lines) if "Start here when a check goes red" in line
    )
    lines[link_at + 2:link_at + 2] = [LINK + "\n", "\n"]
    table_at = next(
        index for index, line in enumerate(lines) if line.startswith("| `config/shared-files.json` | Shared-files table")
    )
    lines[table_at:table_at] = [row + "\n" for row in ROWS]
    with open("README.md", "w", encoding="utf-8", newline="") as handle:
        handle.write("".join(lines))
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
