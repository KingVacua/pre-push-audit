from pathlib import Path

with Path("tests/test_drift_unreadable.py").open("a", encoding="utf-8") as handle:
    handle.write('    def test_p21_unreadable_copy_is_a_finding(self):\n        found = self.check_unreadable(\n            check_checker_drift, os.path.join("scripts", "check_workflows.py")\n        )\n        self.assertEqual(len(found), 1)\n        self.assertIn("o/r/scripts/check_workflows.py:1: P21 ", found[0])\n        self.assertIn("cannot be read", found[0])\n\n')
