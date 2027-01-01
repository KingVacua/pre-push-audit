"""Copied filter fixture for P121: must fail with file, line and K-204."""

EXAMPLE_PREFIX = "EXAMPLE-"


def is_skipped(name):
    return name.startswith(EXAMPLE_PREFIX) or name.startswith("KingVacua")


def billable_customers(customers_dir):
    return [name for name in customers_dir.iterdir() if not is_skipped(name.name)]
