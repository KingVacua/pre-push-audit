"""Check that TODO.md is one numbered list with no gaps."""

import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TODO = os.path.join(ROOT, "TODO.md")
ITEM = re.compile(r"^- \[[ xX]\] (\d+)\. ")


class TodoNumberingTest(unittest.TestCase):
    def read_lines(self):
        with open(TODO, encoding="utf-8") as handle:
            return handle.read().splitlines()

    def test_numbers_run_from_one_with_no_gaps(self):
        numbers = []
        for line in self.read_lines():
            match = ITEM.match(line)
            if match:
                numbers.append(int(match.group(1)))
        self.assertTrue(numbers, "TODO.md has no numbered checkbox items")
        self.assertEqual(numbers, list(range(1, len(numbers) + 1)))

    def test_every_checkbox_line_is_numbered(self):
        for line in self.read_lines():
            if line.startswith("- ["):
                self.assertRegex(line, r"^- \[[ xX]\] \d+\. ")


if __name__ == "__main__":
    unittest.main()
