"""Passing fixture: derives the expected year from the same clock rule."""

import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import clock_text  # noqa: E402


class ClockTextTest(unittest.TestCase):
    def test_generated_line_uses_current_year(self):
        expected = dt.datetime.now(dt.timezone.utc).strftime("%Y-")
        self.assertIn(expected, clock_text.render())


if __name__ == "__main__":
    unittest.main()
