"""Passing fixture for P121: calls the shared owner_dues helper directly."""

import owner_dues


def billable_customers(customers_dir):
    return owner_dues.list_customers(customers_dir)
