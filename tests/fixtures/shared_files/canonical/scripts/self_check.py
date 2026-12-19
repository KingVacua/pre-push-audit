"""Fixture self-check template for P57."""


def workflow_text(cron, keepalive_cron):
    return (
        "name: self-check\n"
        "on:\n"
        "  schedule:\n"
        "    - cron: '%s'\n"
        "    - cron: '%s'\n"
        "jobs:\n"
        "  self-check:\n"
        "    runs-on: ubuntu-latest\n"
    ) % (cron, keepalive_cron)
