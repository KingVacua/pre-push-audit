"""Break fixture: asserts a hardcoded year against clock-derived text."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import clock_text  # noqa: E402


class ClockTextTest(unittest.TestCase):
    def test_generated_line_starts_with_hardcoded_year(self):
        self.assertIn("2026-", clock_text.render())


if __name__ == "__main__":
    unittest.main()
