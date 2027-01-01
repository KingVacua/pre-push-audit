"""Passing fixture for P121: an allow-listed index-only onboarding script."""

import os

EXAMPLE_PREFIX = "EXAMPLE-"


def refresh_index(customers_dir):
    entry = {}
    for name in sorted(os.listdir(customers_dir)):
        if name.upper().startswith(EXAMPLE_PREFIX):
            continue
        if entry.get("demo") is True:
            continue
