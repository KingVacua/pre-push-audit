"""Failing fixture for P123: refresh_index drops the demo marker."""


def refresh_index(customers_dir, changed_folder=None, now=None):
    old = {"demo": True}
    entry = {"folder": "demo-widgets"}
    return entry
