"""Passing fixture for P121: the shared money filter helper itself."""

import os

EXAMPLE_PREFIX = "EXAMPLE-"
OWN_OWNER = "kingvacua"


def is_example_folder(folder):
    return str(folder or "").strip().upper().startswith(EXAMPLE_PREFIX)


def skipped_folders(customers_dir):
    return [name for name in os.listdir(customers_dir) if name == "demo"]
