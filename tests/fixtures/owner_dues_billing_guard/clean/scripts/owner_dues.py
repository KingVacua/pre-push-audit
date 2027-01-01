"""Passing fixture for P123: skips example, demo and KingVacua own-repo folders."""

DEFAULT_OWNER = "KingVacua"
OWN_OWNER = DEFAULT_OWNER.casefold()


def _candidate_folders(customers_dir):
    return []


def _repository_owner(folder, customers_dir, entry, repository=""):
    return "outside"


def is_example_folder(folder):
    return str(folder or "").upper().startswith("EXAMPLE-")


def _is_skipped(customers_dir, folder, entry, repository=""):
    if is_example_folder(folder):
        return True
    if entry.get("demo") is True:
        return True
    return _repository_owner(folder, customers_dir, entry, repository) == OWN_OWNER


def skipped_folders(customers_dir):
    return [
        name
        for name in _candidate_folders(customers_dir)
        if _is_skipped(customers_dir, name, {})
    ]


def list_customers(customers_dir):
    skipped = set(skipped_folders(customers_dir))
    return [name for name in _candidate_folders(customers_dir) if name not in skipped]


def render_body(customers, month, customers_dir="customers"):
    skipped = skipped_folders(customers_dir)
    return "Skipped entries: %d (demo or own-repo, not billed)." % len(skipped)


def open_monthly_issue(customers_dir, repo, owner, date, client):
    skipped = skipped_folders(customers_dir)
    return " Skipped entries: %d (demo or own-repo, not billed)." % len(skipped)
