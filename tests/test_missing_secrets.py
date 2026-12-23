"""Tests for rule P81 (workflow uses of missing repository secrets, K-94)."""

import contextlib
import io
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import check_missing_secrets as ms  # noqa: E402

REPO = "KingVacua/demo"
FINDING_LINE = re.compile(
    r"^%s/\.github/workflows/[^:]+:\d+: P81 (?:secrets|vars) [A-Za-z0-9_]+ "
    r"is used but the repo does not have it$" % re.escape(REPO)
)


def workflow(body, on="push"):
    """Build a workflow with stable line numbers."""
    return (
        "name: demo\n"
        "on:\n"
        "  %s:\n"
        "permissions:\n"
        "  contents: read\n"
        "jobs:\n"
        "  demo:\n"
        "    runs-on: ubuntu-latest\n"
        "    timeout-minutes: 5\n"
        "    steps:\n"
        "%s" % (on, body)
    )


def fake_fetcher(secrets=(), variables=(), skipped=None, calls=None):
    secrets_set = {name.upper() for name in secrets}
    vars_set = {name.upper() for name in variables}

    def fetch(repo_name, token):
        if calls is not None:
            calls.append((repo_name, token))
        if skipped is not None:
            return ("skipped", skipped, None)
        return ("ok", secrets_set, vars_set)

    return fetch


class MissingSecretsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = self.temp.name

    def tearDown(self):
        self.temp.cleanup()

    def write(self, rel, text):
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def run_main(self, argv, token="test-token", fetcher=None):
        env = dict(os.environ)
        if token is None:
            env.pop("GH_TOKEN", None)
        else:
            env["GH_TOKEN"] = token
        out, err = io.StringIO(), io.StringIO()
        fake = fetcher or fake_fetcher()
        with mock.patch.dict(os.environ, env, clear=True):
            with mock.patch.object(ms, "fetch_repo_names", fake):
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = ms.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_missing_secret_is_found_with_exact_line_and_format(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow(
                "      - name: call api\n"
                "        env:\n"
                "          TOKEN: ${{ secrets.NOPE }}\n"
                "        run: echo done\n"
            ),
        )
        findings = ms.check_findings(
            self.root, REPO, "token", fake_fetcher()
        )
        self.assertEqual(len(findings), 1, findings)
        label, line, rule, message = findings[0]
        self.assertEqual(label, REPO + "/.github/workflows/demo.yml")
        self.assertEqual(line, 13)
        self.assertEqual(rule, "P81")
        self.assertEqual(message, "secrets NOPE is used but the repo does not have it")
        lines = ms.check(self.root, REPO, "token", fake_fetcher())
        self.assertEqual(len(lines), 1, lines)
        self.assertRegex(lines[0], FINDING_LINE)
        self.assertEqual(
            lines[0],
            REPO
            + "/.github/workflows/demo.yml:13: P81 secrets NOPE is used but the repo does not have it",
        )

    def test_present_secret_passes(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow(
                "      - env:\n"
                "          TOKEN: ${{ secrets.PRESENT }}\n"
                "        run: echo done\n"
            ),
        )
        self.assertEqual(
            ms.check_findings(self.root, REPO, "token", fake_fetcher(secrets={"PRESENT"})),
            [],
        )

    def test_missing_variable_is_found(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow(
                "      - name: use var\n"
                "        run: echo ${{ vars.NOPE_VAR }}\n"
            ),
        )
        findings = ms.check_findings(self.root, REPO, "token", fake_fetcher())
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("P81", findings[0][2])
        self.assertEqual(
            findings[0][3], "vars NOPE_VAR is used but the repo does not have it"
        )

    def test_present_variable_passes(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow("      - run: echo ${{ vars.PRESENT_VAR }}\n"),
        )
        self.assertEqual(
            ms.check_findings(
                self.root, REPO, "token", fake_fetcher(variables={"PRESENT_VAR"})
            ),
            [],
        )

    def test_if_guard_makes_step_clean(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow(
                "      - name: guarded\n"
                "        if: ${{ secrets.NOPE != '' }}\n"
                "        env:\n"
                "          TOKEN: ${{ secrets.NOPE }}\n"
                "        run: echo done\n"
            ),
        )
        self.assertEqual(ms.check_findings(self.root, REPO, "token", fake_fetcher()), [])

    def test_continue_on_error_makes_step_clean(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow(
                "      - name: soft\n"
                "        continue-on-error: true\n"
                "        env:\n"
                "          TOKEN: ${{ secrets.NOPE }}\n"
                "        run: echo done\n"
            ),
        )
        self.assertEqual(ms.check_findings(self.root, REPO, "token", fake_fetcher()), [])

    def test_continue_on_error_false_is_not_a_guard(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow(
                "      - name: hard\n"
                "        continue-on-error: false\n"
                "        env:\n"
                "          TOKEN: ${{ secrets.NOPE }}\n"
                "        run: echo done\n"
            ),
        )
        self.assertEqual(
            len(ms.check_findings(self.root, REPO, "token", fake_fetcher())), 1
        )

    def test_github_token_is_exempt(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow(
                "      - env:\n"
                "          GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}\n"
                "        run: echo ok\n"
            ),
        )
        calls = []
        self.assertEqual(
            ms.check_findings(
                self.root, REPO, "token", fake_fetcher(calls=calls), cache={}
            ),
            [],
        )
        # GITHUB_TOKEN is the only name, so the API is not called.
        self.assertEqual(calls, [])

    def test_no_token_skips_and_exits_zero(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow("      - run: echo ${{ secrets.NOPE }}\n"),
        )
        code, out, err = self.run_main([self.root, "--repo-name", REPO], token=None)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(out.strip(), "P81: skipped, no GH_TOKEN")
        self.assertEqual(err, "")

    def test_api_403_prints_repo_skipped_and_continues(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow("      - run: echo ${{ secrets.NOPE }}\n"),
        )
        code, out, err = self.run_main(
            [self.root, "--repo-name", REPO],
            fetcher=fake_fetcher(skipped=403),
        )
        self.assertEqual(code, 0, out + err)
        self.assertIn("P81: skipped %s, GitHub API returned 403" % REPO, out)
        self.assertNotIn("P81 secrets", out)
        self.assertNotIn("Traceback", out + err)

    def test_api_404_prints_repo_skipped(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow("      - run: echo ${{ secrets.NOPE }}\n"),
        )
        code, out, err = self.run_main(
            [self.root, "--repo-name", REPO],
            fetcher=fake_fetcher(skipped=404),
        )
        self.assertEqual(code, 0, out + err)
        self.assertIn("P81: skipped %s, GitHub API returned 404" % REPO, out)

    def test_other_api_error_is_a_checker_failure(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow("      - run: echo ${{ secrets.NOPE }}\n"),
        )

        def boom(repo_name, token):
            raise RuntimeError("GitHub API returned 500")

        code, out, err = self.run_main([self.root, "--repo-name", REPO], fetcher=boom)
        self.assertEqual(code, 1, out + err)
        self.assertIn("checker:1: P81 the check itself failed", out)
        self.assertNotIn("Traceback", out + err)

    def test_line_number_is_the_use_line(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow(
                "      - name: first\n"
                "        run: echo one\n"
                "      - name: second\n"
                "        run: echo ${{ secrets.LATE }}\n"
            ),
        )
        findings = ms.check_findings(self.root, REPO, "token", fake_fetcher())
        self.assertEqual(len(findings), 1, findings)
        self.assertEqual(findings[0][1], 14)
        self.assertIn(":14: P81 secrets LATE ", ms.check(self.root, REPO, "token", fake_fetcher())[0])

    def test_two_files_in_one_repo_are_both_checked(self):
        self.write(
            ".github/workflows/one.yml",
            workflow("      - run: echo ${{ secrets.MISSING_ONE }}\n"),
        )
        self.write(
            ".github/workflows/two.yml",
            workflow("      - run: echo ${{ vars.MISSING_TWO }}\n", on="schedule"),
        )
        calls = []
        findings = ms.check_findings(
            self.root, REPO, "token", fake_fetcher(calls=calls), cache={}
        )
        self.assertEqual(len(findings), 2, findings)
        self.assertEqual(
            sorted(item[0] for item in findings),
            [
                REPO + "/.github/workflows/one.yml",
                REPO + "/.github/workflows/two.yml",
            ],
        )
        self.assertEqual(len(calls), 1, calls)

    def test_secrets_used_in_env_block_are_found(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow(
                "      - name: env use\n"
                "        env:\n"
                "          API_TOKEN: ${{ secrets.ENV_ONLY }}\n"
                "        run: echo done\n"
            ),
        )
        findings = ms.check_findings(self.root, REPO, "token", fake_fetcher())
        self.assertEqual(len(findings), 1, findings)
        self.assertEqual(
            findings[0][3], "secrets ENV_ONLY is used but the repo does not have it"
        )
        self.assertEqual(findings[0][1], 13)

    def test_valid_file_with_present_names_reports_nothing(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow(
                "      - name: ok\n"
                "        env:\n"
                "          ONE: ${{ secrets.ONE }}\n"
                "          TWO: ${{ vars.TWO }}\n"
                "          GH: ${{ secrets.GITHUB_TOKEN }}\n"
                "        run: echo ok\n"
            ),
        )
        code, out, err = self.run_main(
            [self.root, "--repo-name", REPO],
            fetcher=fake_fetcher(secrets={"ONE"}, variables={"TWO"}),
        )
        self.assertEqual(code, 0, out + err)
        self.assertIn("0 findings", out)
        self.assertNotIn("P81 secrets", out)
        self.assertNotIn("Traceback", out + err)

    def test_bracket_syntax_for_secrets_and_vars_is_found(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow(
                "      - name: bracket\n"
                "        run: echo ${{ secrets['BRACKET_SECRET'] }} ${{ vars[BRACKET_VAR] }}\n"
            ),
        )
        findings = ms.check_findings(self.root, REPO, "token", fake_fetcher())
        self.assertEqual(len(findings), 2, findings)
        messages = sorted(item[3] for item in findings)
        self.assertEqual(
            messages,
            [
                "secrets BRACKET_SECRET is used but the repo does not have it",
                "vars BRACKET_VAR is used but the repo does not have it",
            ],
        )

    def test_comment_only_use_is_not_a_finding(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow(
                "      # Gate: secrets.ONLY_IN_COMMENT\n"
                "      - run: echo ok\n"
            ),
        )
        self.assertEqual(ms.check_findings(self.root, REPO, "token", fake_fetcher()), [])

    def test_environment_job_is_exempt_from_missing_names(self):
        text = (
            "name: demo\n"
            "on:\n"
            "  push:\n"
            "permissions:\n"
            "  contents: read\n"
            "jobs:\n"
            "  deploy:\n"
            "    environment: production\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    steps:\n"
            "      - env:\n"
            "          TOKEN: ${{ secrets.ENV_SECRET }}\n"
            "        run: echo done\n"
        )
        self.write(".github/workflows/demo.yml", text)
        self.assertEqual(ms.check_findings(self.root, REPO, "token", fake_fetcher()), [])

    def test_nightly_workflow_runs_the_checker_as_its_own_last_step(self):
        with open(
            os.path.join(ROOT, ".github", "workflows", "check-workflows.yml"),
            encoding="utf-8",
        ) as handle:
            text = handle.read()
        self.assertIn("python3 scripts/check_missing_secrets.py", text)
        step_names = re.findall(r"^      - name: (.+)$", text, re.M)
        self.assertTrue(step_names)
        self.assertEqual(step_names[-1], "Check for missing secrets and variables")
        self.assertIn("GH_TOKEN: ${{ secrets.GH_TOKEN }}", text)


if __name__ == "__main__":
    unittest.main()
