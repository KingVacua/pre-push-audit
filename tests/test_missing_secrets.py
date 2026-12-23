"""Tests for rule P81 (workflow uses of missing repository secrets, K-94)."""

import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
import urllib.error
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

    def run_main(self, argv, token="test-token", fetcher=None, patch_fetcher=True):
        env = dict(os.environ)
        if token is None:
            env.pop("GH_TOKEN", None)
        else:
            env["GH_TOKEN"] = token
        out, err = io.StringIO(), io.StringIO()
        fake = fetcher or fake_fetcher()
        patcher = (
            mock.patch.object(ms, "fetch_repo_names", fake)
            if patch_fetcher
            else contextlib.nullcontext()
        )
        with mock.patch.dict(os.environ, env, clear=True):
            with patcher:
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = ms.main(argv)
        return code, out.getvalue(), err.getvalue()

    def check_lines(self, secrets=(), variables=()):
        return ms.check(
            self.root,
            REPO,
            "token",
            fake_fetcher(secrets=secrets, variables=variables),
        )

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

    def test_secret_in_with_input_is_found(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow(
                "      - uses: some/action@3d3c42e5aac5ba805825da76410c181273ba90b1\n"
                "        with:\n"
                "          token: ${{ secrets.WITH_TOKEN }}\n"
            ),
        )
        self.assertEqual(
            self.check_lines(),
            [
                REPO
                + "/.github/workflows/demo.yml:13: P81 secrets WITH_TOKEN is used but the repo does not have it"
            ],
        )

    def test_workflow_env_and_job_env_secrets_are_both_found(self):
        text = (
            "name: demo\n"
            "on:\n"
            "  push:\n"
            "permissions:\n"
            "  contents: read\n"
            "env:\n"
            "  WF_TOKEN: ${{ secrets.WF_SECRET }}\n"
            "jobs:\n"
            "  demo:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    env:\n"
            "      JOB_TOKEN: ${{ secrets.JOB_SECRET }}\n"
            "    steps:\n"
            "      - run: echo ok\n"
        )
        self.write(".github/workflows/demo.yml", text)
        self.assertEqual(
            self.check_lines(),
            [
                REPO
                + "/.github/workflows/demo.yml:7: P81 secrets WF_SECRET is used but the repo does not have it",
                REPO
                + "/.github/workflows/demo.yml:13: P81 secrets JOB_SECRET is used but the repo does not have it",
            ],
        )

    def test_job_env_after_steps_is_found(self):
        text = (
            "name: demo\n"
            "on:\n"
            "  push:\n"
            "permissions:\n"
            "  contents: read\n"
            "jobs:\n"
            "  demo:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    steps:\n"
            "      - run: echo ok\n"
            "    env:\n"
            "      LATE_TOKEN: ${{ secrets.LATE_ENV }}\n"
        )
        self.write(".github/workflows/demo.yml", text)
        self.assertEqual(
            self.check_lines(),
            [
                REPO
                + "/.github/workflows/demo.yml:13: P81 secrets LATE_ENV is used but the repo does not have it"
            ],
        )

    def test_if_expression_guards_secret_use_in_step(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow(
                "      - name: guarded\n"
                "        if: ${{ secrets.IF_SECRET != '' }}\n"
                "        run: echo ${{ secrets.IF_SECRET }}\n"
            ),
        )
        self.assertEqual(self.check_lines(), [])

    def test_if_expression_in_job_is_not_a_finding(self):
        text = (
            "name: demo\n"
            "on:\n"
            "  push:\n"
            "permissions:\n"
            "  contents: read\n"
            "jobs:\n"
            "  demo:\n"
            "    if: ${{ secrets.JOB_IF_SECRET != '' }}\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    steps:\n"
            "      - run: echo ok\n"
        )
        self.write(".github/workflows/demo.yml", text)
        self.assertEqual(self.check_lines(), [])

    def test_if_expression_in_reusable_call_job_is_not_a_finding(self):
        text = (
            "name: demo\n"
            "on:\n"
            "  push:\n"
            "permissions:\n"
            "  contents: read\n"
            "jobs:\n"
            "  call:\n"
            "    if: ${{ secrets.REUSE_IF_SECRET != '' }}\n"
            "    uses: KingVacua/other/.github/workflows/reuse.yml@3d3c42e5aac5ba805825da76410c181273ba90b1\n"
            "    secrets: inherit\n"
        )
        self.write(".github/workflows/demo.yml", text)
        self.assertEqual(self.check_lines(), [])

    def test_continue_on_error_true_step_with_missing_secret_is_clean(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow(
                "      - name: soft\n"
                "        continue-on-error: true\n"
                "        env:\n"
                "          TOKEN: ${{ secrets.SOFT_SECRET }}\n"
                "        run: echo ok\n"
            ),
        )
        self.assertEqual(self.check_lines(), [])

    def test_variable_present_is_clean_and_missing_is_one_vars_finding(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow("      - run: echo ${{ vars.SHARED_VAR }}\n"),
        )
        self.assertEqual(self.check_lines(variables=("SHARED_VAR",)), [])
        expected = [
            REPO
            + "/.github/workflows/demo.yml:11: P81 vars SHARED_VAR is used but the repo does not have it"
        ]
        self.assertEqual(self.check_lines(), expected)
        # A secret with the same name does not make the variable exist.
        self.assertEqual(self.check_lines(secrets=("SHARED_VAR",)), expected)

    def test_same_missing_secret_three_times_gives_three_line_findings(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow(
                "      - name: one\n"
                "        run: echo ${{ secrets.SAME }}\n"
                "      - name: two\n"
                "        run: echo ${{ secrets.SAME }}\n"
                "      - name: three\n"
                "        run: echo ${{ secrets.SAME }}\n"
            ),
        )
        self.assertEqual(
            self.check_lines(),
            [
                REPO
                + "/.github/workflows/demo.yml:12: P81 secrets SAME is used but the repo does not have it",
                REPO
                + "/.github/workflows/demo.yml:14: P81 secrets SAME is used but the repo does not have it",
                REPO
                + "/.github/workflows/demo.yml:16: P81 secrets SAME is used but the repo does not have it",
            ],
        )

    def test_github_token_is_never_a_finding_in_any_shape(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow(
                "      - uses: some/action@3d3c42e5aac5ba805825da76410c181273ba90b1\n"
                "        with:\n"
                "          token: ${{ secrets.GITHUB_TOKEN }}\n"
                "      - name: lower and bracket\n"
                "        env:\n"
                "          A: ${{ secrets.github_token }}\n"
                "          B: ${{ secrets['GITHUB_TOKEN'] }}\n"
                "        run: echo ${{ secrets.GITHUB_TOKEN }}\n"
            ),
        )
        calls = []
        self.assertEqual(
            ms.check_findings(self.root, REPO, "token", fake_fetcher(calls=calls), cache={}),
            [],
        )
        self.assertEqual(calls, [])

    def test_reusable_workflow_call_with_secrets_inherit_is_clean(self):
        text = (
            "name: demo\n"
            "on:\n"
            "  push:\n"
            "permissions:\n"
            "  contents: read\n"
            "jobs:\n"
            "  call:\n"
            "    uses: KingVacua/other/.github/workflows/reuse.yml@3d3c42e5aac5ba805825da76410c181273ba90b1\n"
            "    secrets: inherit\n"
        )
        self.write(".github/workflows/demo.yml", text)
        calls = []
        self.assertEqual(
            ms.check_findings(self.root, REPO, "token", fake_fetcher(calls=calls), cache={}),
            [],
        )
        self.assertEqual(calls, [])

    def test_yaml_anchor_and_block_scalar_keep_line_numbers(self):
        text = (
            "name: demo\n"
            "on:\n"
            "  push:\n"
            "permissions:\n"
            "  contents: read\n"
            "jobs:\n"
            "  demo:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    env: &shared\n"
            "      ANCHORED: ${{ secrets.ANCHOR_SECRET }}\n"
            "    steps:\n"
            "      - name: block\n"
            "        env:\n"
            "          <<: *shared\n"
            "        run: |\n"
            "          echo first\n"
            "          echo ${{ secrets.BLOCK_SECRET }}\n"
        )
        self.write(".github/workflows/demo.yml", text)
        self.assertEqual(
            self.check_lines(),
            [
                REPO
                + "/.github/workflows/demo.yml:11: P81 secrets ANCHOR_SECRET is used but the repo does not have it",
                REPO
                + "/.github/workflows/demo.yml:18: P81 secrets BLOCK_SECRET is used but the repo does not have it",
            ],
        )

    def test_yaml_anchor_on_step_keeps_line_number(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow(
                "      - &first\n"
                "        name: anchored\n"
                "        env:\n"
                "          TOKEN: ${{ secrets.STEP_ANCHOR }}\n"
                "        run: echo ok\n"
            ),
        )
        self.assertEqual(
            self.check_lines(),
            [
                REPO
                + "/.github/workflows/demo.yml:14: P81 secrets STEP_ANCHOR is used but the repo does not have it"
            ],
        )

    def test_whitespace_token_skips_and_exits_zero(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow("      - run: echo ${{ secrets.NOPE }}\n"),
        )
        code, out, err = self.run_main([self.root, "--repo-name", REPO], token="   ")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(out, "P81: skipped, no GH_TOKEN\n")
        self.assertEqual(err, "")

    def test_api_403_from_urlopen_is_skipped_and_exits_zero(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow("      - run: echo ${{ secrets.NOPE }}\n"),
        )

        def forbidden(*args, **kwargs):
            raise urllib.error.HTTPError(
                "https://api.github.com/repos/%s/actions/secrets" % REPO,
                403,
                "Forbidden",
                {},
                None,
            )

        with mock.patch.object(ms.urllib.request, "urlopen", forbidden):
            code, out, err = self.run_main(
                [self.root, "--repo-name", REPO], patch_fetcher=False
            )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(
            out,
            "P81: skipped %s, GitHub API returned 403\n0 findings\n" % REPO,
        )
        self.assertNotIn("Traceback", out + err)
        self.assertEqual(err, "")

    def test_api_403_on_variables_after_secrets_is_skipped_and_exits_zero(self):
        self.write(
            ".github/workflows/demo.yml",
            workflow("      - run: echo ${{ secrets.NOPE }}\n"),
        )

        def fake_get(url, token):
            if "/actions/secrets" in url:
                return {"total_count": 0, "secrets": []}
            raise urllib.error.HTTPError(url, 403, "Forbidden", {}, None)

        with mock.patch.object(ms, "_get_json", fake_get):
            code, out, err = self.run_main(
                [self.root, "--repo-name", REPO], patch_fetcher=False
            )
        self.assertEqual(code, 0, out + err)
        self.assertIn("P81: skipped %s, GitHub API returned 403" % REPO, out)
        self.assertNotIn("P81 secrets", out)
        self.assertNotIn("Traceback", out + err)
        self.assertEqual(err, "")

    def test_two_repos_findings_are_grouped_by_repo_and_sorted(self):
        self.write(
            ".github/workflows/clean.yml",
            workflow("      - run: echo ${{ secrets.PRESENT }}\n"),
        )
        # Write z.yml first to prove the output is sorted, not in write order.
        self.write(
            "clones/bbb/.github/workflows/z.yml",
            workflow("      - run: echo ${{ vars.MISSING_Z }}\n"),
        )
        self.write(
            "clones/bbb/.github/workflows/a.yml",
            workflow("      - run: echo ${{ secrets.MISSING_A }}\n"),
        )
        self.write(
            "contract/contract.json",
            json.dumps(
                {"repos": {"KingVacua/bbb": {}, "KingVacua/aaa": {}}}
            ),
        )
        calls = []

        def fetch(repo_name, token):
            calls.append(repo_name)
            if repo_name == "KingVacua/aaa":
                return ("ok", {"PRESENT"}, set())
            return ("ok", set(), set())

        code, out, err = self.run_main(
            [
                self.root,
                "--repo-name",
                "KingVacua/aaa",
                "--clones",
                os.path.join(self.root, "clones"),
            ],
            fetcher=fetch,
        )
        self.assertEqual(code, 1, out + err)
        self.assertEqual(
            out,
            "KingVacua/bbb/.github/workflows/a.yml:11: P81 secrets MISSING_A is used but the repo does not have it\n"
            "KingVacua/bbb/.github/workflows/z.yml:11: P81 vars MISSING_Z is used but the repo does not have it\n"
            "2 findings\n",
        )
        self.assertEqual(err, "")
        self.assertEqual(calls, ["KingVacua/aaa", "KingVacua/bbb"])

    def test_malformed_yaml_reports_a_finding_not_a_traceback(self):
        self.write(
            ".github/workflows/bad.yml",
            "name: demo\non: push\njobs:\n\tdemo:\n\t  runs-on: ubuntu-latest\n",
        )
        code, out, err = self.run_main([self.root, "--repo-name", REPO])
        self.assertEqual(code, 1, out + err)
        self.assertIn("bad.yml:1: P81 workflow cannot be parsed (tab indentation", out)
        self.assertIn("cannot be checked", out)
        self.assertNotIn("Traceback", out + err)
        self.assertEqual(err, "")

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
