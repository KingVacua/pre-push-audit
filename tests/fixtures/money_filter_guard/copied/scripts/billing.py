"""Break fixture for P121: builds its own folder filter instead of using owner_dues."""

import os


def billable_customers(customers_dir):
    names = []
    for name in sorted(os.listdir(customers_dir)):
        if name.upper().startswith("EXAMPLE-"):
            continue
        if name.casefold().startswith("kingvacua"):
            continue
        names.append(name)
    return names
