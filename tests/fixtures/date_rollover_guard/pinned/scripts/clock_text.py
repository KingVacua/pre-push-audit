"""Small clock-derived text fixture for P120."""

import datetime as dt


def render(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    return "Generated: %s" % now.strftime("%Y-%m-%d")
