"""Passing fixture for P123: refresh_index keeps the demo marker."""


def refresh_index(customers_dir, changed_folder=None, now=None):
    old = {"demo": True}
    entry = {}
    if old.get("demo") is True:
        entry["demo"] = True
    return entry
