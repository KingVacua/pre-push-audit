#!/usr/bin/env python3
"""Tests that the API-heavy schedules are staggered apart (K-166)."""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import schedule_map  # noqa: E402
import workflow_text  # noqa: E402

WORKFLOWS = os.path.join(ROOT, ".github", "workflows")


def slots(filename):
    path = os.path.join(WORKFLOWS, filename)
    with open(path, encoding="utf-8") as handle:
        doc = workflow_text.load_yaml(handle.read())
    crons = schedule_map.schedules_from_doc(doc)
    assert len(crons) == 1, crons
    return crons[0][0], schedule_map.parse_cron(crons[0][0])


def circular_gap(a, b):
    first = a[0] * 60 + a[1]
    second = b[0] * 60 + b[1]
    diff = abs(first - second)
    return min(diff, 1440 - diff)


class ScheduleStaggerTest(unittest.TestCase):
    def test_pr_preflight_and_schedule_health_do_not_share_a_start_minute(self):
        pr_cron, pr_slots = slots("pr-preflight.yml")
        health_cron, health_slots = slots("schedule-health.yml")
        self.assertEqual(pr_slots & health_slots, set(), (pr_cron, health_cron))
        self.assertNotEqual(pr_cron.split()[0], health_cron.split()[0])

    def test_pr_preflight_and_schedule_health_are_at_least_90_minutes_apart(self):
        _pr_cron, pr_slots = slots("pr-preflight.yml")
        _health_cron, health_slots = slots("schedule-health.yml")
        gaps = [
            circular_gap(pr, health)
            for pr in pr_slots
            for health in health_slots
        ]
        self.assertGreaterEqual(min(gaps), 90)


if __name__ == "__main__":
    unittest.main()
