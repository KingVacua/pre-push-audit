"""Automation for the audit of single clock reads in audit scripts."""

import ast
import datetime as dt
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import contract_plan  # noqa: E402
import uptime  # noqa: E402

AUDIT_SCRIPTS = (
    "schedule_health.py",
    "schedule_reliability.py",
    "flake_ledger.py",
    "red_runs.py",
    "ecosystem_report.py",
    "check_schedule_freshness.py",
    "contract_plan.py",
    "uptime.py",
    "heal_missed_schedules.py",
    "open_repeat_issues.py",
)


def clock_calls(node):
    """Count zero-argument datetime.now / time.time calls under one node."""
    total = 0
    for item in ast.walk(node):
        if not isinstance(item, ast.Call) or item.args or item.keywords:
            continue
        func = item.func
        if isinstance(func, ast.Attribute) and func.attr == "now":
            owner = func.value
            if isinstance(owner, ast.Attribute) and owner.attr == "datetime":
                total += 1
            elif isinstance(owner, ast.Name) and owner.id in ("datetime", "dt"):
                total += 1
        if (
            isinstance(func, ast.Attribute)
            and func.attr == "time"
            and isinstance(func.value, ast.Name)
            and func.value.id == "time"
        ):
            total += 1
    return total


class AuditSingleTimestampTest(unittest.TestCase):
    def test_audit_scripts_read_the_clock_at_most_once_per_function(self):
        offenders = []
        for name in AUDIT_SCRIPTS:
            path = os.path.join(SCRIPTS, name)
            with open(path, encoding="utf-8") as handle:
                tree = ast.parse(handle.read(), filename=name)
            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                count = clock_calls(node)
                if count > 1:
                    offenders.append("%s:%s has %d clock reads" % (name, node.name, count))
        self.assertEqual(offenders, [])

    def test_contract_plan_state_uses_one_now_for_generated_at_and_messages(self):
        plans = []
        first = dt.datetime(2026, 12, 20, 12, 0, tzinfo=dt.timezone.utc)
        second = dt.datetime(2026, 12, 20, 12, 5, tzinfo=dt.timezone.utc)
        with mock.patch.object(contract_plan.dt, "datetime") as fake:
            fake.now.side_effect = [first, second]
            fake.timezone = dt.timezone
            result = contract_plan.state(plans)
        self.assertEqual(result["generated_at"], "2026-12-20T12:00:00Z")
        self.assertEqual(fake.now.call_count, 1)

    def test_uptime_build_report_passes_one_now_to_every_status_read(self):
        contract = {"repos": {"KingVacua/One": {}, "KingVacua/Two": {}}}
        now = dt.datetime(2026, 12, 20, 12, 0, tzinfo=dt.timezone.utc)
        seen = []

        def fake_fetch_status(repo, opener=None, now=None):
            seen.append(now)
            return {"repo": repo, "state": "ok"}

        with mock.patch.object(uptime, "fetch_status", side_effect=fake_fetch_status):
            uptime.build_report(contract, now, uptime.DEFAULT_WINDOW, uptime.DEFAULT_TZ)
        self.assertEqual(seen, [now, now])

    def test_uptime_fetch_status_checks_age_with_the_given_now(self):
        now = dt.datetime(2026, 12, 20, 12, 0, tzinfo=dt.timezone.utc)
        import io
        import json

        class Response:
            def read(self):
                body = {
                    "schema_version": 1,
                    "repos": [
                        {
                            "repo": "KingVacua/One",
                            "checked_at": "2026-12-20T11:55:00Z",
                            "maintenance": False,
                            "newest": None,
                            "failed": [],
                            "late": [],
                            "healed": [],
                            "skipped": [],
                        }
                    ],
                }
                return json.dumps(body).encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        real_datetime = dt.datetime

        class NoClock(real_datetime):
            @classmethod
            def now(cls, tz=None):
                raise AssertionError("fetch_status read the clock again")

        with mock.patch.object(uptime.dt, "datetime", NoClock):
            result = uptime.fetch_status("KingVacua/One", opener=lambda *a, **k: Response(), now=now)
        self.assertEqual(result["state"], "ok")


if __name__ == "__main__":
    unittest.main()
