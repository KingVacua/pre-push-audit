#!/usr/bin/env python3
"""Unit tests for scripts/hardening_rules.py: rules P11 to P19."""

import os
import subprocess
import sys
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import check_all  # noqa: E402
import hardening_rules as hr  # noqa: E402

SHA = "11bd71901bbe5b1630ceea73d27597364c9af683"
CLEAN = """
# Purpose: Test workflow.
# State: live
permissions: {contents: read}
concurrency:
  group: t-${{ github.ref }}
  cancel-in-progress: false
jobs:
  t:
    permissions:
      contents: read
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@SHAHERE  # v4.2.2
        with:
          persist-credentials: false
      - run: echo ok
""".replace("SHAHERE", SHA)


class Repo:
    """A throwaway git repo with workflow files."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        subprocess.run(["git", "init", "-q", self.root], check=False, capture_output=True)

    def workflow(self, body, name="ci.yml"):
        text = textwrap.dedent(body).lstrip("\n")
        if not any(line.startswith("on:") for line in text.splitlines()):
            text = "on: [push, pull_request]\n" + text
        path = os.path.join(self.root, ".github", "workflows", name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def write(self, rel, content):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)

    def found(self, rule):
        return [f for f in hr.check_repo(self.root, "o/r") if f[2] == rule]

    def close(self):
        self.tmp.cleanup()


class Base(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.addCleanup(self.repo.close)

    def workflow(self, body, name="ci.yml"):
        self.repo.workflow(body, name)

    def count(self, rule):
        return len(self.repo.found(rule))


class P11Test(Base):
    def test_flags_a_workflow_with_no_permissions(self):
        self.workflow(
            """
            jobs:
              t:
                timeout-minutes: 5
                steps:
                  - run: echo ok
            """
        )
        self.assertEqual(self.count("P11"), 1)

    def test_accepts_permissions_at_the_top_or_on_every_job(self):
        self.workflow(CLEAN)
        self.assertEqual(self.count("P11"), 0)
        self.workflow(
            """
            jobs:
              a:
                permissions: {contents: read}
                timeout-minutes: 5
                steps:
                  - run: echo a
              b:
                permissions: {}
                timeout-minutes: 5
                steps:
                  - run: echo b
            """,
            name="two.yml",
        )
        self.assertEqual(self.count("P11"), 0)


class P12Test(Base):
    def test_flags_a_job_with_no_timeout(self):
        self.workflow(
            """
            permissions: {contents: read}
            jobs:
              t:
                steps:
                  - run: echo ok
            """
        )
        self.assertEqual(self.count("P12"), 1)

    def test_reusable_workflow_takes_no_timeout(self):
        self.workflow(
            """
            permissions: {contents: read}
            jobs:
              call:
                uses: ./.github/workflows/reuse.yml
            """
        )
        self.assertEqual(self.count("P12"), 0)
        self.workflow(
            """
            permissions: {contents: read}
            jobs:
              call:
                uses: ./.github/workflows/reuse.yml
                timeout-minutes: 10
            """,
            name="bad.yml",
        )
        self.assertEqual(self.count("P12"), 1)


class P13Test(Base):
    def test_flags_a_missing_concurrency(self):
        self.workflow(
            """
            permissions: {contents: read}
            jobs:
              t:
                timeout-minutes: 5
                steps:
                  - run: echo ok
            """
        )
        self.assertEqual(self.count("P13"), 1)

    def test_accepts_a_reusable_workflow_with_no_concurrency(self):
        self.workflow(
            """
            on:
              workflow_call:
            permissions: {contents: read}
            jobs:
              t:
                timeout-minutes: 5
                steps:
                  - run: echo ok
            """
        )
        self.assertEqual(self.count("P13"), 0)

    def test_cancel_in_progress_is_flaggged_on_a_writing_job(self):
        self.workflow(
            """
            permissions: {contents: write}
            concurrency:
              group: t
              cancel-in-progress: true
            jobs:
              t:
                timeout-minutes: 5
                steps:
                  - run: git push origin HEAD:main
            """
        )
        self.assertEqual(self.count("P13"), 1)

    def test_cancel_false_is_accepted_on_a_writing_job(self):
        self.workflow(
            """
            permissions: {contents: write}
            concurrency:
              group: t
              cancel-in-progress: false
            jobs:
              t:
                timeout-minutes: 5
                steps:
                  - run: git push origin HEAD:main
            """
        )
        self.assertEqual(self.count("P13"), 0)

    def test_cancel_true_is_fine_when_no_job_writes(self):
        self.workflow(
            """
            permissions: {contents: read}
            concurrency:
              group: t
              cancel-in-progress: true
            jobs:
              t:
                timeout-minutes: 5
                steps:
                  - run: echo ok
            """
        )
        self.assertEqual(self.count("P13"), 0)


class P14Test(Base):
    def test_flags_a_checkout_that_keeps_the_token(self):
        self.workflow(
            """
            permissions: {contents: read}
            jobs:
              t:
                timeout-minutes: 5
                steps:
                  - uses: actions/checkout@SHAHERE  # v4.2.2
                  - run: echo ok
            """.replace("SHAHERE", SHA)
        )
        self.assertEqual(self.count("P14"), 1)

    def test_accepts_persist_false_and_a_pushing_job(self):
        self.workflow(
            """
            permissions: {contents: write}
            jobs:
              read:
                timeout-minutes: 5
                steps:
                  - uses: actions/checkout@SHAHERE  # v4.2.2
                    with:
                      persist-credentials: false
                  - run: echo ok
              write:
                timeout-minutes: 5
                steps:
                  - uses: actions/checkout@SHAHERE  # v4.2.2
                  - run: git push origin HEAD:main
            """.replace("SHAHERE", SHA)
        )
        self.assertEqual(self.count("P14"), 0)


class P15Test(Base):
    def test_flags_a_secret_inside_the_script(self):
        self.workflow(
            """
            permissions: {contents: read}
            jobs:
              t:
                timeout-minutes: 5
                steps:
                  - run: git config credential.helper "${{ secrets.GH_TOKEN }}"
            """
        )
        self.assertEqual(self.count("P15"), 1)

    def test_flags_a_secret_in_an_argument(self):
        self.workflow(
            """
            permissions: {contents: read}
            jobs:
              t:
                timeout-minutes: 5
                steps:
                  - env:
                      RENDER_API_KEY: ${{ secrets.RENDER_API_KEY }}
                    run: |
                      curl --header "Authorization: Bearer $RENDER_API_KEY" https://api.example.com
            """
        )
        self.assertEqual(self.count("P15"), 1)

    def test_flags_an_echo_of_a_secret(self):
        self.workflow(
            """
            permissions: {contents: read}
            jobs:
              t:
                timeout-minutes: 5
                steps:
                  - env:
                      TOKEN: ${{ secrets.TOKEN }}
                    run: |
                      echo "token is $TOKEN"
            """
        )
        self.assertEqual(self.count("P15"), 1)

    def test_accepts_a_guard_line_and_an_env_only_secret(self):
        self.workflow(
            """
            permissions: {contents: read}
            jobs:
              t:
                timeout-minutes: 5
                steps:
                  - env:
                      TOKEN: ${{ secrets.TOKEN }}
                    run: |
                      [[ -n "${TOKEN:-}" ]] || { echo '::error::TOKEN is not set'; exit 1; }
                      gh api /rate_limit
            """
        )
        self.assertEqual(self.count("P15"), 0)


class P16Test(Base):
    def test_flags_a_guard_that_does_not_name_the_secret(self):
        self.workflow(
            """
            permissions: {contents: read}
            jobs:
              t:
                timeout-minutes: 5
                steps:
                  - env:
                      NOTION_TOKEN: ${{ secrets.NOTION_TOKEN }}
                    run: |
                      if [ -z "${NOTION_TOKEN:-}" ]; then
                        echo "::error::A token is not set."
                        exit 1
                      fi
            """
        )
        self.assertEqual(self.count("P16"), 1)

    def test_accepts_a_guard_that_names_the_secret(self):
        self.workflow(
            """
            permissions: {contents: read}
            jobs:
              t:
                timeout-minutes: 5
                steps:
                  - env:
                      NOTION_TOKEN: ${{ secrets.NOTION_TOKEN }}
                    run: |
                      if [ -z "${NOTION_TOKEN:-}" ]; then
                        echo "::error::NOTION_TOKEN is not set."
                        exit 1
                      fi
            """
        )
        self.assertEqual(self.count("P16"), 0)


class P17Test(Base):
    def cron_workflow(self, cron, name):
        self.workflow(
            """
            on:
              schedule:
                - cron: '%s'
            permissions: {contents: read}
            jobs:
              t:
                timeout-minutes: 5
                steps:
                  - run: echo ok
            """ % cron,
            name=name,
        )

    def test_flags_two_workflows_on_the_same_minute(self):
        self.cron_workflow("7,22,37,52 * * * *", "a.yml")
        self.cron_workflow("7,22,37,52 * * * *", "b.yml")
        self.assertEqual(self.count("P17"), 1)

    def test_accepts_two_workflows_on_different_minutes(self):
        self.cron_workflow("7,22,37,52 * * * *", "a.yml")
        self.cron_workflow("3,18,33,48 * * * *", "b.yml")
        self.assertEqual(self.count("P17"), 0)


class P18Test(Base):
    BODY = """
        on:
          schedule:
            - cron: '23 3 * * *'
        permissions: {contents: read}
        jobs:
          t:
            timeout-minutes: 5
            steps:
              - run: echo ok
        """

    def test_flags_a_schedule_with_no_keepalive(self):
        self.workflow(self.BODY)
        self.assertEqual(self.count("P18"), 1)

    def test_accepts_a_keepalive_file_or_writer(self):
        self.workflow(self.BODY)
        self.repo.write(".github/keepalive.md", "# Keepalive\n")
        self.assertEqual(self.count("P18"), 0)
        os.remove(os.path.join(self.repo.root, ".github", "keepalive.md"))
        self.workflow(
            """
            on:
              schedule:
                - cron: '23 3 * * *'
            permissions: {contents: write}
            jobs:
              t:
                timeout-minutes: 5
                steps:
                  - run: git push origin HEAD:main
            """,
            name="writer.yml",
        )
        self.workflow(
            """
            on: [push]
            permissions: {contents: read}
            jobs:
              t:
                timeout-minutes: 5
                steps:
                  - run: echo ok
            """,
            name="ci.yml",
        )
        self.assertEqual(self.count("P18"), 0)


class P19Test(Base):
    def test_flags_a_sha_without_a_release_comment(self):
        self.workflow(CLEAN.replace("  # v4.2.2", ""))
        self.assertEqual(self.count("P19"), 1)

    def test_accepts_a_sha_with_the_release(self):
        self.workflow(CLEAN)
        self.assertEqual(self.count("P19"), 0)


class AllRulesTest(Base):
    def test_check_all_reports_both_rule_sets(self):
        self.workflow(
            """
            jobs:
              t:
                steps:
                  - uses: actions/checkout@v4
            """
        )
        rules = {f[2] for f in check_all.check_repo(self.repo.root, "o/r")}
        self.assertIn("P2", rules)
        self.assertIn("P11", rules)

    def test_check_all_is_clean_on_a_clean_repo(self):
        self.workflow(CLEAN)
        self.assertEqual(check_all.check_repo(self.repo.root, "o/r"), [])


if __name__ == "__main__":
    unittest.main()
