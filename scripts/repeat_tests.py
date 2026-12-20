#!/usr/bin/env python3
"""Run the full unittest suite several times in a row and stop on any red run.

The default is 20 runs so a flaky test is seen before merge. Run it with a
parallel busy loop when changing timeout, signal, sleep or ordering tests.

Usage:
    python3 scripts/repeat_tests.py [--count N] [--python PATH]

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys

DEFAULT_REPEATS = 20
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run_suite(python):
    return subprocess.run(
        [python, "-m", "unittest", "discover", "-s", "tests", "-q"],
        cwd=ROOT,
    ).returncode


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run the full test suite repeatedly.")
    parser.add_argument(
        "--count",
        type=int,
        default=DEFAULT_REPEATS,
        help="number of runs in a row (default: %d)" % DEFAULT_REPEATS,
    )
    parser.add_argument("--python", default=sys.executable, help="Python executable to use")
    args = parser.parse_args(argv)
    if args.count < 1:
        print("Error: --count must be at least 1", file=sys.stderr)
        return 2
    for number in range(1, args.count + 1):
        code = run_suite(args.python)
        print("run %d/%d: %s" % (number, args.count, "pass" if code == 0 else "FAIL (exit %d)" % code))
        if code != 0:
            return code
    print("All %d runs passed." % args.count)
    return 0


if __name__ == "__main__":
    sys.exit(main())
