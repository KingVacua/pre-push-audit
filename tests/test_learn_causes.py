"""Tests for scripts/learn_causes.py."""

import contextlib
import datetime as dt
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import learn_causes as lc  # noqa: E402

NOW = dt.datetime(2026, 12, 16, 12, 0, 0, tzinfo=dt.timezone.utc)

CAUSES = """# CI causes

## 2026-12-14 - red on main after a green PR (K-2) - SomeRepo

Cause (K-2): PR was green, then its merge commit went red on main after merge.

Rule (K-2): after every merge, check the newest run on main, not only the PR run.
"""


def run_item(run_id, hour=9):
    return {
        "id": run_id,
        "name": "ci",
        "conclusion": "failure",
        "created_at": (NOW - dt.timedelta(days=1)).replace(hour=hour, minute=0, second=0, microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "html_url": "https://github.com/KingVacua/Alpha/actions/runs/%s" % run_id,
    }


def job_item(job_id, step="Run tests", conclusion="failure"):
    return {
        "id": job_id,
        "name": "check",
        "status": "completed",
        "conclusion": conclusion,
        "steps": [
            {"name": "Set up", "status": "completed", "conclusion": "success"},
            {"name": step, "status": "completed", "conclusion": conclusion},
        ],
    }


class FakeClient:
    def __init__(self, repos, limit_after=None):
        self.repos = repos
        self.limit_after = limit_after
        self.calls = 0

    def get(self, path):
        self.calls += 1
        parsed = urllib.parse.urlsplit(path)
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) < 4 or parts[0] != "repos":
            raise AssertionError("unexpected API path: %s" % path)
        repo = parts[1] + "/" + parts[2]
        rest = "/".join(parts[3:])
        data = self.repos[repo]
        if self.limit_after is not None and self.calls > self.limit_after:
            raise lc.schedule_reliability.LimitReached(
                "GitHub API rate limit reached (HTTP 403, remaining 0)"
            )
        if rest == "actions/runs":
            runs = data.get("runs", [])
            return {"total_count": len(runs), "workflow_runs": runs}
        if rest.startswith("actions/runs/") and rest.endswith("/jobs"):
            run_id = int(rest.split("/")[2])
            jobs = data.get("jobs", {}).get(str(run_id), [job_item(run_id)])
            return {"total_count": len(jobs), "jobs": jobs}
        raise AssertionError("unexpected API path: %s" % path)

    def get_log(self, repo, job_id):
        if self.limit_after is not None and self.calls > self.limit_after:
            raise lc.schedule_reliability.LimitReached(
                "GitHub API rate limit reached (HTTP 403, remaining 0)"
            )
        return self.repos[repo].get("logs", {}).get(str(job_id), "Error: boom\n")


class LearnCausesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.contract_path = os.path.join(self.tmp, "contract.json")
        self.causes_path = os.path.join(self.tmp, "ci-causes.md")
        self.out_dir = os.path.join(self.tmp, "reports", "learned")
        self.summary = os.path.join(self.tmp, "summary.md")
        with open(self.contract_path, "w", encoding="utf-8") as handle:
            json.dump({"schema_version": 1, "repos": {"KingVacua/Alpha": {}}}, handle)
        with open(self.causes_path, "w", encoding="utf-8") as handle:
            handle.write(CAUSES)

    def run_main(self, client):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = lc.main(
                [
                    "--contract",
                    self.contract_path,
                    "--causes",
                    self.causes_path,
                    "--out-dir",
                    self.out_dir,
                    "--summary",
                    self.summary,
                ],
                client=client,
                now=NOW,
            )
        return code, out.getvalue(), err.getvalue()

    def report(self):
        path = os.path.join(self.out_dir, "2026-12-16.md")
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def test_two_failures_with_the_same_signature_make_one_group_with_count_two(self):
        client = FakeClient(
            {
                "KingVacua/Alpha": {
                    "runs": [run_item(101), run_item(102)],
                    "logs": {
                        "101": "Running tests\nError: boom\n",
                        "102": "Running tests\nError: boom\n",
                    },
                }
            }
        )
        code, _out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        text = self.report()
        self.assertIn("| new | Run tests :: error boom | 2 |", text)
        self.assertIn("### new: Run tests :: error boom", text)

    def test_signature_matching_k2_prints_known_k2(self):
        client = FakeClient(
            {
                "KingVacua/Alpha": {
                    "runs": [run_item(101)],
                    "logs": {"101": "Error: red on main after a green PR\n"},
                }
            }
        )
        code, _out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        text = self.report()
        self.assertIn("known K-2", text)
        self.assertIn("- known K-2:", text)

    def test_signature_with_no_match_prints_new_with_blank_prevention_line(self):
        client = FakeClient(
            {
                "KingVacua/Alpha": {
                    "runs": [run_item(101)],
                    "logs": {"101": "Error: unknown widget exploded\n"},
                }
            }
        )
        code, _out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        text = self.report()
        self.assertIn("| new | Run tests :: error unknown widget exploded | 1 |", text)
        self.assertIn("Prevention rule:\n", text)
        self.assertIn("plans/knowledge/ci-causes.md", text)

    def test_numbers_in_an_error_line_do_not_split_one_group(self):
        client = FakeClient(
            {
                "KingVacua/Alpha": {
                    "runs": [run_item(101), run_item(102)],
                    "logs": {
                        "101": "Error: command failed with exit code 1\n",
                        "102": "Error: command failed with exit code 2\n",
                    },
                }
            }
        )
        code, _out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        text = self.report()
        self.assertIn("| new | Run tests :: error command failed with exit code <n> | 2 |", text)
        self.assertEqual(text.count("### new:"), 1)
        self.assertIn("- Count: 2", text)

    def test_rate_limit_prints_its_line_and_still_writes_the_table(self):
        with open(self.contract_path, "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "schema_version": 1,
                    "repos": {"KingVacua/Alpha": {}, "KingVacua/Beta": {}},
                },
                handle,
            )
        client = FakeClient(
            {
                "KingVacua/Alpha": {
                    "runs": [run_item(101)],
                    "logs": {"101": "Error: boom\n"},
                },
                "KingVacua/Beta": {"runs": []},
            },
            limit_after=2,
        )
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        text = self.report()
        self.assertIn("Rate limit hit:", text)
        self.assertIn("| new | Run tests :: error boom | 1 |", text)
        self.assertIn("Missing: KingVacua/Beta", text)
        self.assertIn("Rate limit hit:", out)
        with open(self.summary, encoding="utf-8") as handle:
            summary = handle.read()
        self.assertIn("Rate limit hit:", summary)
        self.assertIn("| new | Run tests :: error boom | 1 |", summary)
        with open(self.causes_path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), CAUSES)


if __name__ == "__main__":
    unittest.main()
