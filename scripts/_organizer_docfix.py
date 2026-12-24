#!/usr/bin/env python3
import os


def replace_once(path, old, new):
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    count = text.count(old)
    if count != 1:
        raise SystemExit("%s: expected one match, got %d" % (path, count))
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text.replace(old, new, 1))


def main():
    if not os.path.isfile(".github/workflows/organizer-docfix.yml"):
        raise SystemExit("run from the PR branch checkout")
    replace_once(
        "docs/OPERATIONS.md",
        "The table lists 71 scheduled triggers across 62 scheduled workflow files",
        "The table lists 70 scheduled triggers across 61 scheduled workflow files",
    )
    replace_once(
        "docs/OPERATIONS.md",
        "not counted in the 71 scheduled triggers or 62 scheduled workflow files",
        "not counted in the 70 scheduled triggers or 61 scheduled workflow files",
    )
    print("DOC_FIX_OK")


if __name__ == "__main__":
    main()
