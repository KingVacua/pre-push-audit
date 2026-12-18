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

import knowledge_check  # noqa: E402
import learn_causes as lc  # noqa: E402

NOW = dt.datetime(2026, 12, 16, 12, 0, 0, tzinfo=dt.timezone.utc)

CAUSES = """# CI causes

## 2026-12-14 - red on main after a green PR (K-2) - SomeRepo

Seen: 2026-12-14

Symptom: the merge commit went red on main after a green PR.

Cause (K-2): PR was green, then its merge commit went red on main after merge.

Evidence: run 123.

Fixed by: check the newest run on main.

Did not work: checking only the PR run.

Prevention (K-2): after every merge, check the newest run on main, not only the PR run.

Guard: P21

Status: closed.
"""


AMBIG_CAUSES = CAUSES + """
## 2026-12-15 - main went red after a green PR again (K-3) - SomeRepo

Seen: 2026-12-15

Symptom: the main branch went red after a green PR again.

Cause (K-3): the green PR merged and the commit on main went red.

Evidence: run 456.

Fixed by: check main after the green PR.

Did not work: checking only the green PR.

Prevention (K-3): after a green PR merges, check the newest run on main.

Guard: manual - no checker rule covers this yet.

Status: closed.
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

    def test_new_cause_report_has_a_complete_draft_entry_that_passes_the_check(self):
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
        self.assertIn("plans/knowledge/ci-causes.md", text)
        self.assertIn("```markdown\n", text)
        draft = text.split("```markdown\n", 1)[1].split("\n```", 1)[0]
        for field in ("Seen:", "Symptom:", "Cause (", "Evidence:", "Fixed by:", "Did not work:", "Prevention (", "Guard: manual - ", "Status: open."):
            self.assertIn(field, draft)
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as handle:
            rules = handle.read()
        combined = CAUSES + "\n" + draft + "\n"
        self.assertEqual(knowledge_check.check_findings(combined, rules), [])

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

    def test_two_failures_with_same_real_error_and_different_noise_stay_one_group(self):
        client = FakeClient(
            {
                "KingVacua/Alpha": {
                    "runs": [run_item(101), run_item(102)],
                    "logs": {
                        "101": "2026-12-16T10:15:25.3358641Z\n##[group]Run tests\nif grep -E 'ERROR:' out.log; then\n  echo '::error::noise'\nshell: /usr/bin/bash --noprofile --norc -e -o pipefail {0}\nset -e\nError: missing config config/a.yml\nPost job cleanup.\nProcess completed with exit code 1.\n",
                        "102": "\n\n##[group]Run tests\nset -o pipefail\nif-no-files-found: error\nError: missing config config/b.yml\n##[endgroup]\n",
                    },
                }
            }
        )
        code, _out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        text = self.report()
        self.assertIn("| new | Run tests :: error missing config <path> | 2 |", text)
        self.assertEqual(text.count("### new:"), 1)

    def test_quota_failure_is_counted_separately_from_causes(self):
        client = FakeClient(
            {
                "KingVacua/Alpha": {
                    "runs": [run_item(101), run_item(102)],
                    "logs": {
                        "101": "Error: HTTP 403: API rate limit exceeded\n",
                        "102": "Error: unknown widget exploded\n",
                    },
                }
            }
        )
        code, _out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        text = self.report()
        self.assertIn("Read 1 failing run(s).", text)
        self.assertIn("API quota failures skipped: 1.", text)
        self.assertIn("| new | Run tests :: error unknown widget exploded | 1 |", text)
        self.assertEqual(text.count("### new:"), 1)
        self.assertNotIn("rate limit", text.split("### new:", 1)[1].lower())

    def test_missing_or_unreadable_log_gives_a_plain_missing_line(self):
        class MissingLogClient(FakeClient):
            def get_log(self, repo, job_id):
                return None

        class UnreadableLogClient(FakeClient):
            def get_log(self, repo, job_id):
                raise OSError("log storage is gone")

        cases = (
            ("missing", MissingLogClient, "missing"),
            ("unreadable", UnreadableLogClient, "cannot read job log"),
        )
        for name, client_class, needle in cases:
            with self.subTest(case=name):
                with open(self.causes_path, encoding="utf-8") as handle:
                    before = handle.read()
                client = client_class(
                    {
                        "KingVacua/Alpha": {
                            "runs": [run_item(101, hour=8)],
                            "logs": {"101": "Error: boom\n"},
                        }
                    }
                )
                code, out, err = self.run_main(client)
                combined = out + err
                self.assertEqual(code, 0, combined)
                self.assertNotIn("Traceback", combined)
                self.assertIn("Missing:", out)
                self.assertIn("101", out)
                self.assertIn(needle, out.lower())
                with open(self.causes_path, encoding="utf-8") as handle:
                    self.assertEqual(handle.read(), before)

    def test_unmatched_group_is_new_and_does_not_edit_the_knowledge_file(self):
        client = FakeClient(
            {
                "KingVacua/Alpha": {
                    "runs": [run_item(101)],
                    "logs": {"101": "Error: unknown widget exploded\n"},
                }
            }
        )
        with open(self.causes_path, "rb") as handle:
            before = handle.read()
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertNotIn("Traceback", out + err)
        self.assertIn("| new | Run tests :: error unknown widget exploded | 1 |", out)
        with open(self.causes_path, "rb") as handle:
            self.assertEqual(handle.read(), before)

    def test_group_matching_two_k_entries_is_reported_ambiguous(self):
        with open(self.causes_path, "w", encoding="utf-8") as handle:
            handle.write(AMBIG_CAUSES)
        with open(self.causes_path, "rb") as handle:
            before = handle.read()
        client = FakeClient(
            {
                "KingVacua/Alpha": {
                    "runs": [run_item(101)],
                    "logs": {"101": "Error: red on main after a green PR\n"},
                }
            }
        )
        code, out, err = self.run_main(client)
        combined = out + err
        self.assertEqual(code, 0, combined)
        self.assertNotIn("Traceback", combined)
        self.assertIn("ambiguous", out.lower())
        self.assertIn("K-2", out)
        self.assertIn("K-3", out)
        self.assertNotIn("### new:", out)
        with open(self.causes_path, "rb") as handle:
            self.assertEqual(handle.read(), before)

    def test_malformed_input_json_gives_a_plain_line_and_writes_nothing(self):
        with open(self.contract_path, "w", encoding="utf-8") as handle:
            handle.write("{\"repos\": {")
        with open(self.causes_path, "rb") as handle:
            before = handle.read()
        code, out, err = self.run_main(FakeClient({}))
        combined = out + err
        self.assertEqual(code, 1, combined)
        self.assertNotIn("Traceback", combined)
        self.assertIn("Learned causes not written", err)
        self.assertFalse(os.path.exists(self.out_dir))
        with open(self.causes_path, "rb") as handle:
            self.assertEqual(handle.read(), before)

    def test_never_writes_the_knowledge_file_even_when_paths_collide(self):
        client = FakeClient(
            {
                "KingVacua/Alpha": {
                    "runs": [run_item(101)],
                    "logs": {"101": "Error: boom\n"},
                }
            }
        )
        with open(self.causes_path, "rb") as handle:
            before = handle.read()
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = lc.main(
                [
                    "--contract", self.contract_path,
                    "--causes", self.causes_path,
                    "--out-dir", os.path.dirname(self.causes_path),
                    "--summary", self.causes_path,
                ],
                client=client,
                now=NOW,
            )
        self.assertNotIn("Traceback", out.getvalue() + err.getvalue())
        self.assertNotEqual(code, 0)
        with open(self.causes_path, "rb") as handle:
            self.assertEqual(handle.read(), before)

        collision_dir = os.path.join(self.tmp, "collision")
        os.makedirs(collision_dir, exist_ok=True)
        collision_causes = os.path.join(collision_dir, "2026-12-16.md")
        shutil.copy(self.causes_path, collision_causes)
        with open(collision_causes, "rb") as handle:
            before = handle.read()
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = lc.main(
                [
                    "--contract", self.contract_path,
                    "--causes", collision_causes,
                    "--out-dir", collision_dir,
                ],
                client=client,
                now=NOW,
            )
        self.assertNotIn("Traceback", out.getvalue() + err.getvalue())
        self.assertNotEqual(code, 0)
        with open(collision_causes, "rb") as handle:
            self.assertEqual(handle.read(), before)

    def test_unicode_odd_markdown_is_not_silently_missed(self):
        long_line = "x" * 100000
        text = CAUSES.replace(
            "## 2026-12-14 - red on main after a green PR (K-2) - SomeRepo",
            "## 2026-12-14 - red on main after a green PR (K-2) - SomeRepo   ",
        ).replace("Evidence: run 123.", "Evidence: " + long_line + ".")
        text = "\ufeff" + text.replace("\n", "\r\n")
        with open(self.causes_path, "w", encoding="utf-8") as handle:
            handle.write(text)
        entries = lc.load_entries(self.causes_path)
        self.assertEqual([entry["id"] for entry in entries], ["K-2"])
        client = FakeClient(
            {
                "KingVacua/Alpha": {
                    "runs": [run_item(101)],
                    "logs": {"101": "Error: red on main after a green PR\n"},
                }
            }
        )
        with open(self.causes_path, "rb") as handle:
            before = handle.read()
        code, out, err = self.run_main(client)
        combined = out + err
        self.assertEqual(code, 0, combined)
        self.assertNotIn("Traceback", combined)
        self.assertIn("known K-2", out)
        with open(self.causes_path, "rb") as handle:
            self.assertEqual(handle.read(), before)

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


class ErrorLineFilterTest(unittest.TestCase):
    def picked(self, log):
        lines = lc.error_lines(log)
        self.assertTrue(lines, log)
        return lines[0]

    def test_skips_echoed_command_lines(self):
        log = "Run tests\nif grep -nE 'ERROR:' out.log; then\n  echo '::error::bad'\nError: real failure\n"
        self.assertEqual(self.picked(log), "Error: real failure")

    def test_skips_step_headers(self):
        log = "##[group]Run tests\n##[endgroup]\nComplete job name: check\nError: real failure\n"
        self.assertEqual(self.picked(log), "Error: real failure")

    def test_skips_setup_and_teardown_noise(self):
        log = "shell: /usr/bin/bash --noprofile --norc -e -o pipefail {0}\nwith:\n  fetch-depth: 0\nif-no-files-found: error\nPost job cleanup.\nError: real failure\n"
        self.assertEqual(self.picked(log), "Error: real failure")

    def test_skips_git_fetch_and_passing_test_lines(self):
        log = (
            "From https://github.com/KingVacua/VacuaInterval\n"
            " * [new branch]      apollyon/missing-records -> origin/apollyon/missing-records\n"
            "Switched to a new branch 'main'\n"
            "branch 'main' set up to track 'origin/main'.\n"
            "test_item_larger_than_capacity_is_blocked_not_dropped (test_renewal.GroupTests) ... ok\n"
            "Ran 47 tests in 0.251s\n"
            "OK\n"
            "UNREGISTERED self-check.yml\n"
        )
        self.assertEqual(self.picked(log), "UNREGISTERED self-check.yml")

    def test_skips_set_e_and_pipefail_lines(self):
        log = "set -euo pipefail\nset -o pipefail\nset -e\nError: real failure\n"
        self.assertEqual(self.picked(log), "Error: real failure")

    def test_skips_timestamps(self):
        log = "2026-12-16T10:15:25.3358641Z\n2026-12-16T10:15:25.3358641Z Error: real failure\n2026-12-16T10:15:25.3358641Z Process completed with exit code 1.\n"
        self.assertEqual(self.picked(log), "Error: real failure")

    def test_skips_blank_lines(self):
        log = "\n\n   \nError: real failure\n\n"
        self.assertEqual(self.picked(log), "Error: real failure")

    def test_picks_the_only_real_error_line(self):
        log = "shell: /usr/bin/bash -e -o pipefail {0}\nif-no-files-found: error\necho '::error::noise'\nProcess completed with exit code 1.\nAssertionError: expected 2, got 1\n"
        self.assertEqual(self.picked(log), "AssertionError: expected 2, got 1")

    def test_freshness_lane_blames_the_freshness_line_not_the_shell(self):
        log = (
            "shell: /usr/bin/bash --noprofile --norc -e -o pipefail {0}\n"
            " * [new branch]      apollyon/missing-records -> origin/apollyon/missing-records\n"
            "## freshness: FAIL\n"
            "Commit: `98871aa5533d38b2fa7763938862d767122f1691`\n"
            'Stages: `{"tests": "FAIL", "review_checkpoint": "PASS"}`\n'
            "##[error]Process completed with exit code 1.\n"
            "if-no-files-found: error\n"
        )
        line = self.picked(log)
        self.assertEqual(line, "## freshness: FAIL")
        signature, _key = lc.make_signature("Run lane and write structured evidence", line)
        self.assertEqual(signature, "Run lane and write structured evidence :: freshness fail")


if __name__ == "__main__":
    unittest.main()
