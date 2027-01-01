"""Passing fixture: pins the clock with a fixed date passed to production."""

import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import clock_text  # noqa: E402


class ClockTextTest(unittest.TestCase):
    def test_generated_line_with_fixed_clock(self):
        fixed = dt.datetime(2027, 12, 31, 23, 59, tzinfo=dt.timezone.utc)
        self.assertIn("2027-12-31", clock_text.render(now=fixed))


if __name__ == "__main__":
    unittest.main()
