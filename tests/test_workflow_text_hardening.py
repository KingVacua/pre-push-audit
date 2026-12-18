#!/usr/bin/env python3
"""Adversarial tests for P36, P44 and P45 workflow text validators."""

import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import check_all  # noqa: E402
import check_gate_tools as wgt  # noqa: E402
import check_workflow_arguments as warg  # noqa: E402
import check_workflow_commands as wc  # noqa: E402
import check_workflow_git as wg  # noqa: E402
import check_workflow_paths as wpath  # noqa: E402
import check_workflow_permissions as wperm  # noqa: E402
import check_workflow_secrets as wsec  # noqa: E402
import check_workflow_shell as ws  # noqa: E402
import check_workflow_state as wstate  # noqa: E402
import check_workflow_yaml as wyaml  # noqa: E402
import workflow_text as cw  # noqa: E402

MODULES = (
    ("P36", wc, "check_workflow_commands.py"),
    ("P44", ws, "check_workflow_shell.py"),
    ("P45", wg, "check_workflow_git.py"),
)
REMAINING_MODULES = (
    ("P43", wyaml, "check_workflow_yaml.py"),
    ("P53", wpath, "check_workflow_paths.py"),
    ("P37", wperm, "check_workflow_permissions.py"),
    ("P39", wsec, "check_workflow_secrets.py"),
    ("P38", warg, "check_workflow_arguments.py"),
    ("P25", wstate, "check_workflow_state.py"),
    ("P41", wgt, "check_gate_tools.py"),
)
ALL_MODULES = MODULES + REMAINING_MODULES

UNSAFE = (
    "true; set -Eeuo pipefail; echo ${{ github.event.issue.title }}; "
    "git commit -m x"
)
FINDING_RE = re.compile(r"^(?P<path>.+?):(?P<line>\d+): (?P<rule>P\d+) (?P<text>.+)$")


class SharedModuleTest(unittest.TestCase):
    def test_validators_use_hardened_module_and_canonical_copy_is_unchanged(self):
        for _rule, _module, name in ALL_MODULES:
            text = Path(SCRIPTS, name).read_text(encoding="utf-8")
            self.assertIn("import workflow_text as check_workflows", text, name)
        canonical = Path(SCRIPTS, "check_workflows.py").read_text(encoding="utf-8")
        self.assertNotIn("workflow_scan", canonical)


class WorkflowTextHardeningTest(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix="workflow-hardening-")
        self.addCleanup(shutil.rmtree, self.base, True)
        self.count = 0

    def new_repo(self):
        self.count += 1
        repo = os.path.join(self.base, "repo-%d" % self.count)
        os.makedirs(repo)
        return repo

    def write(self, repo, rel, text, binary=False):
        path = os.path.join(repo, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if binary:
            with open(path, "wb") as handle:
                handle.write(text)
        else:
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write(text)
        return path

    def workflow_text(self, run_value, step_name="x", job_name="t", container=True):
        job_key = '  "%s":' % job_name if job_name == "" else "  %s:" % job_name
        step_name_line = '      - name: "%s"' % step_name
        container_line = "    container: alpine:3.19\n" if container else ""
        return (
            "# Purpose: Hostile test.\n"
            "# State: live\n"
            "on: [push]\n"
            "permissions: {contents: read}\n"
            "jobs:\n"
            + job_key
            + "\n"
            "    runs-on: ubuntu-latest\n"
            + container_line
            + "    steps:\n"
            + step_name_line
            + "\n"
            + "        run: "
            + run_value
            + "\n"
        )

    def block_run(self, lines, style="|"):
        indented = "\n".join("          " + line for line in lines)
        return self.workflow_text(style + "\n" + indented)

    def assert_plain(self, findings, rule, label="check"):
        self.assertTrue(findings, "%s returned no finding" % label)
        for line in findings:
            self.assertNotIn("Traceback", line, line)
            self.assertNotIn("\n", line, line)
            self.assertIsNotNone(FINDING_RE.match(line), line)
            self.assertIn(": %s " % rule, line)
            self.assertLess(len(line), 1200, line)

    def check_modules(self, repo):
        return {rule: module.check(repo, "o/r") for rule, module, _ in MODULES}

    # ------------------------------------------------------------------ #
    # 1. Hostile workflow YAML
    # ------------------------------------------------------------------ #

    def test_hostile_yaml_variants_fail_without_traceback(self):
        quoted_double = (
            '        run: "echo \\"#\\"; ' + UNSAFE + '"\n'
        )
        quoted_single = (
            "        run: 'echo ''it''; " + UNSAFE + "'\n"
        )
        double_doc = (
            "# Purpose: Hostile test.\n# State: live\non: [push]\n"
            "permissions: {contents: read}\njobs:\n  t:\n"
            "    runs-on: ubuntu-latest\n    container: alpine:3.19\n"
            "    steps:\n      - name: x\n" + quoted_double
        )
        single_doc = double_doc.replace(quoted_double, quoted_single)
        crlf = self.block_run([UNSAFE]).replace("\n", "\r\n")
        anchor_doc = (
            "# Purpose: Hostile test.\n# State: live\non: [push]\n"
            "permissions: {contents: read}\njobs:\n  t:\n"
            "    runs-on: ubuntu-latest\n    container: alpine:3.19\n"
            "    steps: &steps\n      - name: x\n        run: |\n"
            "          " + UNSAFE + "\n"
            "  u:\n    runs-on: ubuntu-latest\n    steps: *steps\n"
        )
        top_alias_doc = (
            "# Purpose: Hostile test.\n# State: live\nx-step: &step\n"
            "  name: x\n  run: |\n    " + UNSAFE + "\n"
            "on: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n"
            "    container: alpine:3.19\n    steps:\n      - *step\n"
        )
        cases = {
            "single_quotes": single_doc,
            "double_quotes_escape_comment": double_doc,
            "backslashes": self.block_run(
                [
                    'echo "C:\\\\temp\\\\x" \\',
                    "true; set -Eeuo pipefail; echo ${{ github.event.issue.title }}; git commit -m x",
                ]
            ),
            "dollar_and_backticks": self.block_run(
                [
                    'echo "$HOME" `printf x`; ' + UNSAFE,
                ]
            ),
            "unicode_and_emoji": self.block_run(
                ['echo "héllo 😀"; ' + UNSAFE],
                style="|-",
            ),
            "crlf": crlf,
            "tabs_in_run": self.block_run(["\t" + UNSAFE]),
            "very_long_line": self.block_run(
                ["true; echo " + ("x" * 200000) + "; " + UNSAFE.split("; ", 1)[1]]
            ),
            "block_scalar_literal": self.block_run(
                ["true; set -Eeuo pipefail;", "echo ${{ github.event.issue.title }};", "git commit -m x"]
            ),
            "block_scalar_folded": self.block_run(
                ["true; set -Eeuo pipefail;", "echo ${{ github.event.issue.title }};", "git commit -m x"],
                style=">-",
            ),
            "anchor_and_alias": anchor_doc,
            "top_level_anchor_alias": top_alias_doc,
        }
        for name, text in cases.items():
            with self.subTest(case=name):
                repo = self.new_repo()
                self.write(repo, ".github/workflows/ci.yml", text)
                found = self.check_modules(repo)
                for rule, lines in found.items():
                    self.assert_plain(lines, rule, "%s/%s" % (name, rule))

    def test_empty_names_and_empty_jobs_shapes_fail_plainly(self):
        cases = {
            "empty_step_and_job_name": (
                "# Purpose: Hostile test.\n# State: live\non: [push]\n"
                "permissions: {contents: read}\njobs:\n  \"\":\n"
                "    runs-on: ubuntu-latest\n    container: alpine:3.19\n"
                "    steps:\n      - name: \"\"\n        run: |\n"
                "          " + UNSAFE + "\n"
            ),
            "empty_workflow": "",
            "no_jobs_key": "on: [push]\nname: test\n",
            "jobs_null": "on: [push]\njobs: null\n",
            "jobs_list": (
                "on: [push]\njobs:\n  - name: t\n    steps:\n"
                "      - name: x\n        run: |\n          " + UNSAFE + "\n"
            ),
            "tab_indentation": (
                "on: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n"
                "    steps:\n      - name: x\n\trun: |\n\t  " + UNSAFE + "\n"
            ),
            "unresolved_alias": (
                "on: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n"
                "    steps: *missing\n"
            ),
        }
        for name, text in cases.items():
            with self.subTest(case=name):
                repo = self.new_repo()
                self.write(repo, ".github/workflows/ci.yml", text)
                for rule, module, script in MODULES:
                    found = module.check(repo, "o/r")
                    self.assert_plain(found, rule, "%s/%s" % (name, rule))
                    if name in ("empty_step_and_job_name",):
                        if rule in ("P44", "P45"):
                            self.assertTrue(any("unnamed" in line for line in found), found)

    def test_hostile_cli_prints_plain_finding_not_traceback(self):
        cases = {
            "tab_indentation": "on: [push]\njobs:\n  t:\n\trun: x\n",
            "unresolved_alias": "on: [push]\njobs:\n  t:\n    steps: *missing\n",
        }
        for name, text in cases.items():
            for rule, module, script in MODULES:
                with self.subTest(case=name, script=script):
                    repo = self.new_repo()
                    self.write(repo, ".github/workflows/ci.yml", text)
                    result = subprocess.run(
                        [sys.executable, os.path.join(SCRIPTS, script), repo, "--repo-name", "o/r"],
                        capture_output=True,
                        text=True,
                        env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
                        timeout=30,
                    )
                    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                    combined = result.stdout + result.stderr
                    self.assertNotIn("Traceback", combined)
                    self.assertTrue(any(": %s " % rule in line for line in result.stdout.splitlines()), combined)

    # ------------------------------------------------------------------ #
    # 2. Files: symlinks, unreadable and size cap
    # ------------------------------------------------------------------ #

    def test_symlinked_workflow_file_outside_repo_is_refused_other_file_checked(self):
        for rule, module, script in MODULES:
            with self.subTest(script=script):
                repo = self.new_repo()
                os.makedirs(os.path.join(repo, ".github", "workflows"))
                outside = os.path.join(self.base, "outside-%s.yml" % rule)
                self.write(
                    self.base,
                    os.path.basename(outside),
                    self.workflow_text("|\n          " + UNSAFE, step_name="OUTSIDE_MARKER"),
                )
                os.symlink(outside, os.path.join(repo, ".github", "workflows", "evil.yml"))
                self.write(
                    repo,
                    ".github/workflows/good.yml",
                    self.workflow_text("|\n          " + UNSAFE),
                )
                found = module.check(repo, "o/r")
                self.assert_plain(found, rule)
                bad = [line for line in found if "evil.yml" in line]
                good = [line for line in found if "good.yml" in line]
                self.assertEqual(len(bad), 1, found)
                self.assertIn("outside", bad[0].lower())
                self.assertNotIn("OUTSIDE_MARKER", "\n".join(found))
                self.assertTrue(good, found)

    def test_symlinked_workflows_folder_outside_repo_is_refused(self):
        for rule, module, script in MODULES:
            with self.subTest(script=script):
                repo = self.new_repo()
                os.makedirs(os.path.join(repo, ".github"))
                outside = os.path.join(self.base, "outside-dir-%s" % rule)
                os.makedirs(outside)
                self.write(
                    outside,
                    "evil.yml",
                    self.workflow_text("|\n          " + UNSAFE, step_name="OUTSIDE_MARKER"),
                )
                os.symlink(outside, os.path.join(repo, ".github", "workflows"))
                found = module.check(repo, "o/r")
                self.assert_plain(found, rule)
                self.assertEqual(len(found), 1, found)
                self.assertIn(".github/workflows", found[0])
                self.assertIn("outside", found[0].lower())
                self.assertNotIn("OUTSIDE_MARKER", "\n".join(found))

    def test_unreadable_file_gives_one_plain_line_and_other_file_still_checked(self):
        for rule, module, script in MODULES:
            with self.subTest(script=script):
                repo = self.new_repo()
                bad = self.write(repo, ".github/workflows/bad.yml", "on: [push]\n")
                self.write(
                    repo,
                    ".github/workflows/good.yml",
                    self.workflow_text("|\n          " + UNSAFE),
                )
                os.chmod(bad, 0)
                try:
                    try:
                        with open(bad, "rb"):
                            pass
                    except OSError:
                        pass
                    else:
                        # Running as root can still read mode 0 files; a
                        # directory named *.yml is unreadable for every user.
                        os.remove(bad)
                        os.makedirs(bad)
                    found = module.check(repo, "o/r")
                    self.assert_plain(found, rule)
                    bad_lines = [line for line in found if "bad.yml" in line]
                    good_lines = [line for line in found if "good.yml" in line]
                    self.assertEqual(len(bad_lines), 1, found)
                    self.assertIn("read", bad_lines[0].lower())
                    self.assertTrue(good_lines, found)
                finally:
                    if os.path.isfile(bad):
                        os.chmod(bad, stat.S_IRUSR | stat.S_IWUSR)

    def test_file_over_size_cap_gives_one_plain_line_and_other_file_still_checked(self):
        for rule, module, script in MODULES:
            with self.subTest(script=script):
                repo = self.new_repo()
                self.write(
                    repo,
                    ".github/workflows/big.yml",
                    ("on: [push]\n# " + ("x" * (cw.MAX_WORKFLOW_BYTES + 10))).encode("utf-8"),
                    binary=True,
                )
                self.write(
                    repo,
                    ".github/workflows/good.yml",
                    self.workflow_text("|\n          " + UNSAFE),
                )
                found = module.check(repo, "o/r")
                self.assert_plain(found, rule)
                big = [line for line in found if "big.yml" in line]
                good = [line for line in found if "good.yml" in line]
                self.assertEqual(len(big), 1, found)
                self.assertIn("size limit", big[0].lower())
                self.assertTrue(good, found)

    def test_invalid_utf8_file_gives_one_plain_line_and_other_file_still_checked(self):
        for rule, module, script in MODULES:
            with self.subTest(script=script):
                repo = self.new_repo()
                self.write(
                    repo,
                    ".github/workflows/bad.yml",
                    b"on: [push]\n\xff\xfe\x00\n",
                    binary=True,
                )
                self.write(
                    repo,
                    ".github/workflows/good.yml",
                    self.workflow_text("|\n          " + UNSAFE),
                )
                found = module.check(repo, "o/r")
                self.assert_plain(found, rule)
                bad = [line for line in found if "bad.yml" in line]
                good = [line for line in found if "good.yml" in line]
                self.assertEqual(len(bad), 1, found)
                self.assertIn("UTF-8", bad[0])
                self.assertTrue(good, found)

    # ------------------------------------------------------------------ #
    # 3. No false pass: negative and positive tests for every check
    # ------------------------------------------------------------------ #

    def test_shell_check_negative_unsafe_and_positive_clean(self):
        repo = self.new_repo()
        self.write(
            repo,
            ".github/workflows/ci.yml",
            self.workflow_text("|\n          set -Eeuo pipefail\n          echo ok"),
        )
        negative = ws.check(repo, "o/r")
        self.assert_plain(negative, "P44")
        clean_repo = self.new_repo()
        self.write(
            clean_repo,
            ".github/workflows/ci.yml",
            self.workflow_text(
                "|\n          set -Eeuo pipefail\n          echo ok"
            ).replace("        run:", "        shell: bash\n        run:"),
        )
        self.assertEqual(ws.check(clean_repo, "o/r"), [])

    def test_commands_check_negative_unsafe_and_positive_clean(self):
        repo = self.new_repo()
        self.write(
            repo,
            ".github/workflows/ci.yml",
            self.workflow_text("|\n          echo ${{ github.event.issue.title }}"),
        )
        negative = wc.check(repo, "o/r")
        self.assert_plain(negative, "P36")
        clean_repo = self.new_repo()
        # env belongs to the step, not the run block.
        self.write(
            clean_repo,
            ".github/workflows/ci.yml",
            self.workflow_text("|\n          printf '%s\\n' \"$ISSUE_BODY\"").replace(
                "      - name: x\n",
                "      - name: x\n        env:\n          ISSUE_BODY: ${{ github.event.issue.title }}\n",
            ),
        )
        self.assertEqual(wc.check(clean_repo, "o/r"), [])

    def test_git_check_negative_unsafe_and_positive_clean(self):
        identity = (
            "    env:\n"
            "      GIT_AUTHOR_NAME: bot\n"
            "      GIT_AUTHOR_EMAIL: bot@example.com\n"
            "      GIT_COMMITTER_NAME: bot\n"
            "      GIT_COMMITTER_EMAIL: bot@example.com\n"
        )
        repo = self.new_repo()
        self.write(
            repo,
            ".github/workflows/ci.yml",
            self.workflow_text("|\n          git commit -m x").replace(
                "    steps:\n", identity + "    steps:\n"
            ),
        )
        negative = wg.check(repo, "o/r")
        self.assert_plain(negative, "P45")
        clean_repo = self.new_repo()
        self.write(
            clean_repo,
            ".github/workflows/ci.yml",
            self.workflow_text(
                "|\n          git add -A -- .\n          git commit -m x"
            ).replace("    steps:\n", identity + "    steps:\n"),
        )
        self.assertEqual(wg.check(clean_repo, "o/r"), [])

    def test_echo_and_real_command_on_one_line_is_not_skipped(self):
        repo = self.new_repo()
        self.write(
            repo,
            ".github/workflows/ci.yml",
            self.workflow_text(
                "|\n          echo \"git push origin main\"; git commit -m x"
            ),
        )
        found = wg.check(repo, "o/r")
        self.assert_plain(found, "P45")
        self.assertTrue(any("git commit" in line for line in found), found)

    # ------------------------------------------------------------------ #
    # 4. Output: sorted, byte-identical, hash-seed independent
    # ------------------------------------------------------------------ #

    def snapshot_tree(self, root):
        state = {}
        for current, dirs, files in os.walk(root):
            dirs.sort()
            for name in sorted(dirs):
                full = os.path.join(current, name)
                state[os.path.relpath(full, root) + "/"] = (
                    "dir",
                    os.stat(full).st_mtime_ns,
                )
            for name in sorted(files):
                full = os.path.join(current, name)
                with open(full, "rb") as handle:
                    body = handle.read()
                state[os.path.relpath(full, root)] = (
                    body,
                    os.stat(full).st_mtime_ns,
                )
        return state

    def test_findings_sorted_and_hashseed_independent(self):
        repo = self.new_repo()
        self.write(
            repo,
            ".github/workflows/b.yml",
            self.workflow_text("|\n          " + UNSAFE, step_name="b"),
        )
        self.write(
            repo,
            ".github/workflows/a.yml",
            self.workflow_text(
                "|\n          " + UNSAFE + "\n          " + UNSAFE,
                step_name="a",
            ),
        )
        for rule, module, script in MODULES:
            with self.subTest(script=script):
                outputs = []
                for seed in ("1", "2"):
                    for _ in range(2):
                        env = dict(
                            os.environ,
                            PYTHONDONTWRITEBYTECODE="1",
                            PYTHONHASHSEED=seed,
                        )
                        result = subprocess.run(
                            [
                                sys.executable,
                                os.path.join(SCRIPTS, script),
                                repo,
                                "--repo-name",
                                "o/r",
                            ],
                            capture_output=True,
                            env=env,
                            timeout=30,
                        )
                        self.assertEqual(result.returncode, 1, result.stderr)
                        self.assertNotIn(b"Traceback", result.stdout + result.stderr)
                        outputs.append(result.stdout)
                self.assertEqual(len(set(outputs)), 1, "output changed between runs or seeds")
                lines = [
                    line
                    for line in outputs[0].decode("utf-8").splitlines()
                    if FINDING_RE.match(line)
                ]
                self.assertTrue(lines)
                keys = []
                for line in lines:
                    match = FINDING_RE.match(line)
                    self.assertIn(": %s " % rule, line)
                    keys.append((match.group("path"), int(match.group("line"))))
                self.assertEqual(keys, sorted(keys), lines)

    # ------------------------------------------------------------------ #
    # 5. Arguments and read-only runs
    # ------------------------------------------------------------------ #

    def test_unknown_flag_and_missing_value_give_one_plain_error_line(self):
        repo = self.new_repo()
        self.write(
            repo,
            ".github/workflows/ci.yml",
            self.workflow_text("|\n          echo ok"),
        )
        for rule, module, script in MODULES:
            script_path = os.path.join(SCRIPTS, script)
            for label, args in (
                ("unknown-flag", [repo, "--bogus"]),
                ("unknown-flag-long", [repo, "--bogus-" + ("x" * 500)]),
                ("missing-value", [repo, "--repo-name"]),
                ("missing-clones-value", [repo, "--clones"]),
            ):
                with self.subTest(script=script, case=label):
                    result = subprocess.run(
                        [sys.executable, script_path] + args,
                        capture_output=True,
                        text=True,
                        env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
                        timeout=30,
                    )
                    self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                    self.assertEqual(result.stdout, "")
                    lines = result.stderr.splitlines()
                    self.assertEqual(len(lines), 1, result.stderr)
                    self.assertTrue(lines[0].startswith("Error: "), lines[0])
                    self.assertNotIn("usage:", result.stderr.lower())
                    self.assertNotIn("Traceback", result.stderr)
                    self.assertLess(len(lines[0]), 400)

    def test_sole_help_flag_prints_usage(self):
        for rule, module, script in MODULES:
            script_path = os.path.join(SCRIPTS, script)
            for flag in ("--help", "-h"):
                with self.subTest(script=script, flag=flag):
                    result = subprocess.run(
                        [sys.executable, script_path, flag],
                        capture_output=True,
                        text=True,
                        env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
                        timeout=30,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn("usage:", result.stdout.lower())
                    self.assertNotIn("Traceback", result.stdout + result.stderr)

    def test_read_only_runs_write_nothing(self):
        repo = self.new_repo()
        self.write(
            repo,
            ".github/workflows/ci.yml",
            self.workflow_text("|\n          " + UNSAFE),
        )
        work = os.path.join(self.base, "work-%d" % self.count)
        os.makedirs(work, exist_ok=True)
        before = self.snapshot_tree(self.base)
        for rule, module, script in MODULES:
            with self.subTest(script=script):
                result = subprocess.run(
                    [
                        sys.executable,
                        os.path.join(SCRIPTS, script),
                        repo,
                        "--repo-name",
                        "o/r",
                    ],
                    cwd=work,
                    capture_output=True,
                    text=True,
                    env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
                    timeout=30,
                )
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertEqual(self.snapshot_tree(self.base), before)

    def test_check_all_still_includes_all_three_rules(self):
        repo = self.new_repo()
        self.write(
            repo,
            ".github/workflows/ci.yml",
            self.workflow_text("|\n          " + UNSAFE),
        )
        rules = {finding[2] for finding in check_all.check_repo(repo, "o/r")}
        self.assertTrue({"P36", "P44", "P45"}.issubset(rules), rules)


    # ------------------------------------------------------------------ #
    # 6. Remaining workflow checkers (P25, P37, P38, P39, P41, P43, P53)
    # ------------------------------------------------------------------ #

    def test_remaining_hostile_yaml_variants_fail_plainly(self):
        cases = {
            "empty_workflow": "",
            "no_jobs_key": "on: [push]\nname: test\n",
            "jobs_null": "on: [push]\njobs: null\n",
            "jobs_list": (
                "on: [push]\njobs:\n  - name: t\n    steps:\n      - run: echo ok\n"
            ),
            "jobs_empty": "on: [push]\njobs: {}\n",
            "empty_steps": (
                "on: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n"
                "    steps: []\n"
            ),
            "steps_null": (
                "on: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n"
                "    steps: null\n"
            ),
            "steps_inline_scalar": (
                "on: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n"
                "    steps: echo ok\n"
            ),
            "empty_job": "on: [push]\njobs:\n  t: {}\n",
            "job_list": "on: [push]\njobs:\n  t:\n    - name: x\n",
            "empty_step": (
                "on: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n"
                "    steps:\n      - name: x\n"
            ),
            "step_list": (
                "on: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n"
                "    steps:\n      - - run: echo ok\n"
            ),
            "tab_indentation": (
                "on: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n"
                "    steps:\n      - run: echo ok\n\trun: |\n\t  echo ok\n"
            ),
            "unclosed_double_quote": (
                "on: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n"
                "    steps:\n      - run: \"echo unclosed\n"
            ),
            "unclosed_single_quote": (
                "on: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n"
                "    steps:\n      - run: 'echo unclosed\n"
            ),
            "unknown_alias": (
                "on: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n"
                "    steps: *missing\n"
            ),
            "very_long_line": (
                "on: [push]\nname: " + ("x" * 200000) + "\njobs: null\n"
            ),
        }
        for name, text in cases.items():
            with self.subTest(case=name):
                repo = self.new_repo()
                self.write(repo, ".github/workflows/ci.yml", text)
                for rule, module, script in REMAINING_MODULES:
                    found = module.check(repo, "o/r")
                    self.assert_plain(found, rule, "%s/%s" % (name, rule))

    def test_remaining_valid_crlf_unicode_and_quoted_hash_pass(self):
        crlf = self.workflow_text("echo ok", step_name="héllo 😀").replace(
            "\n", "\r\n"
        )
        quoted = (
            "# Purpose: Test.\n# State: live\non: [push]\n"
            "permissions: {contents: read}\njobs:\n  t:\n"
            "    runs-on: ubuntu-latest\n    steps:\n"
            "      - name: quoted\n"
            '        run: "echo \\"# not a comment\\"; echo ok"\n'
        )
        for name, text in (("crlf_unicode", crlf), ("quoted_hash", quoted)):
            with self.subTest(case=name):
                repo = self.new_repo()
                self.write(repo, ".github/workflows/ci.yml", text)
                for rule, module, script in REMAINING_MODULES:
                    self.assertEqual(
                        module.check(repo, "o/r"), [], "%s/%s" % (name, script)
                    )

    def test_explicit_block_scalar_indent_is_not_a_false_positive(self):
        text = (
            "# Purpose: Test.\n# State: live\non: [push]\n"
            "permissions: {contents: read}\njobs:\n  t:\n"
            "    runs-on: ubuntu-latest\n    steps:\n"
            "      - name: explicit indent\n        run: |2\n          echo ok\n"
        )
        repro = self.new_repo()
        self.write(repro, ".github/workflows/ci.yml", text)
        for rule, module, script in REMAINING_MODULES:
            with self.subTest(script=script):
                self.assertEqual(module.check(repro, "o/r"), [], script)

    def test_valid_flow_root_is_still_skipped_and_malformed_flow_root_fails(self):
        valid = (
            "{name: ci, on: [push], permissions: {contents: read}, "
            "jobs: {t: {runs-on: ubuntu-latest, steps: [{run: echo ok}]}}}\n"
        )
        malformed = valid.rstrip("\n").rstrip("}") + "\n"
        for name, text, expect_finding in (
            ("valid", valid, False),
            ("malformed", malformed, True),
        ):
            with self.subTest(case=name):
                repo = self.new_repo()
                self.write(repo, ".github/workflows/ci.yml", text)
                for rule, module, script in REMAINING_MODULES:
                    found = module.check(repo, "o/r")
                    if expect_finding:
                        self.assert_plain(found, rule, "%s/%s" % (name, script))
                    else:
                        self.assertEqual(found, [], "%s/%s" % (name, script))

    def test_remaining_symlinked_workflow_file_outside_repo_is_refused(self):
        for rule, module, script in REMAINING_MODULES:
            with self.subTest(script=script):
                repo = self.new_repo()
                os.makedirs(os.path.join(repo, ".github", "workflows"))
                outside = os.path.join(self.base, "outside-remaining-%s.yml" % rule)
                self.write(
                    self.base,
                    os.path.basename(outside),
                    self.workflow_text("echo ok", step_name="OUTSIDE_MARKER"),
                )
                os.symlink(outside, os.path.join(repo, ".github", "workflows", "evil.yml"))
                self.write(repo, ".github/workflows/good.yml", "on: [push]\n")
                found = module.check(repo, "o/r")
                self.assert_plain(found, rule)
                bad = [line for line in found if "evil.yml" in line]
                good = [line for line in found if "good.yml" in line]
                self.assertEqual(len(bad), 1, found)
                self.assertIn("outside", bad[0].lower())
                self.assertNotIn("OUTSIDE_MARKER", "\n".join(found))
                self.assertTrue(good, found)

    def test_remaining_symlinked_workflows_folder_outside_repo_is_refused(self):
        for rule, module, script in REMAINING_MODULES:
            with self.subTest(script=script):
                repo = self.new_repo()
                os.makedirs(os.path.join(repo, ".github"))
                outside = os.path.join(self.base, "outside-remaining-dir-%s" % rule)
                os.makedirs(outside)
                self.write(
                    outside,
                    "evil.yml",
                    self.workflow_text("echo ok", step_name="OUTSIDE_MARKER"),
                )
                os.symlink(outside, os.path.join(repo, ".github", "workflows"))
                found = module.check(repo, "o/r")
                self.assert_plain(found, rule)
                self.assertEqual(len(found), 1, found)
                self.assertIn(".github/workflows", found[0])
                self.assertIn("outside", found[0].lower())
                self.assertNotIn("OUTSIDE_MARKER", "\n".join(found))

    def test_remaining_unreadable_file_gives_one_plain_line_and_other_file_is_checked(self):
        for rule, module, script in REMAINING_MODULES:
            with self.subTest(script=script):
                repo = self.new_repo()
                bad = os.path.join(repo, ".github", "workflows", "bad.yml")
                os.makedirs(bad)
                self.write(repo, ".github/workflows/good.yml", "on: [push]\n")
                found = module.check(repo, "o/r")
                self.assert_plain(found, rule)
                bad_lines = [line for line in found if "bad.yml" in line]
                good_lines = [line for line in found if "good.yml" in line]
                self.assertEqual(len(bad_lines), 1, found)
                self.assertIn("read", bad_lines[0].lower())
                self.assertTrue(good_lines, found)

    def test_remaining_oversized_file_gives_one_plain_line_and_other_file_is_checked(self):
        for rule, module, script in REMAINING_MODULES:
            with self.subTest(script=script):
                repo = self.new_repo()
                self.write(
                    repo,
                    ".github/workflows/big.yml",
                    ("on: [push]\n# " + ("x" * (cw.MAX_WORKFLOW_BYTES + 10))).encode("utf-8"),
                    binary=True,
                )
                self.write(repo, ".github/workflows/good.yml", "on: [push]\n")
                found = module.check(repo, "o/r")
                self.assert_plain(found, rule)
                big = [line for line in found if "big.yml" in line]
                good = [line for line in found if "good.yml" in line]
                self.assertEqual(len(big), 1, found)
                self.assertIn("size limit", big[0].lower())
                self.assertTrue(good, found)

    def test_remaining_invalid_utf8_file_gives_one_plain_line_and_other_file_is_checked(self):
        for rule, module, script in REMAINING_MODULES:
            with self.subTest(script=script):
                repo = self.new_repo()
                self.write(
                    repo,
                    ".github/workflows/bad.yml",
                    b"on: [push]\n\xff\xfe\x00\n",
                    binary=True,
                )
                self.write(repo, ".github/workflows/good.yml", "on: [push]\n")
                found = module.check(repo, "o/r")
                self.assert_plain(found, rule)
                bad = [line for line in found if "bad.yml" in line]
                good = [line for line in found if "good.yml" in line]
                self.assertEqual(len(bad), 1, found)
                self.assertIn("UTF-8", bad[0])
                self.assertTrue(good, found)

    def test_remaining_findings_sorted_and_hashseed_independent(self):
        repo = self.new_repo()
        self.write(repo, ".github/workflows/b.yml", "on: [push]\n")
        self.write(repo, ".github/workflows/a.yml", "on: [push]\n")
        for rule, module, script in REMAINING_MODULES:
            with self.subTest(script=script):
                outputs = []
                for seed in ("1", "2"):
                    for _ in range(2):
                        env = dict(
                            os.environ,
                            PYTHONDONTWRITEBYTECODE="1",
                            PYTHONHASHSEED=seed,
                        )
                        result = subprocess.run(
                            [sys.executable, os.path.join(SCRIPTS, script), repo, "--repo-name", "o/r"],
                            capture_output=True,
                            env=env,
                            timeout=30,
                        )
                        self.assertEqual(result.returncode, 1, result.stderr)
                        self.assertNotIn(b"Traceback", result.stdout + result.stderr)
                        outputs.append(result.stdout)
                self.assertEqual(len(set(outputs)), 1, "%s output changed between runs or seeds" % script)
                lines = [
                    line
                    for line in outputs[0].decode("utf-8").splitlines()
                    if FINDING_RE.match(line)
                ]
                self.assertTrue(lines, script)
                keys = []
                for line in lines:
                    match = FINDING_RE.match(line)
                    self.assertIn(": %s " % rule, line)
                    keys.append((match.group("path"), int(match.group("line"))))
                self.assertEqual(keys, sorted(keys), lines)

    def test_remaining_unknown_flag_and_missing_value_give_one_plain_error_line(self):
        repo = self.new_repo()
        self.write(repo, ".github/workflows/ci.yml", self.workflow_text("echo ok"))
        for rule, module, script in REMAINING_MODULES:
            script_path = os.path.join(SCRIPTS, script)
            cases = [
                ("unknown-flag", [repo, "--bogus"]),
                ("unknown-flag-long", [repo, "--bogus-" + ("x" * 500)]),
                ("missing-value", [repo, "--repo-name"]),
            ]
            if script == "check_workflow_state.py":
                cases.append(("missing-root", []))
            else:
                cases.append(("missing-clones-value", [repo, "--clones"]))
            for label, args in cases:
                with self.subTest(script=script, case=label):
                    result = subprocess.run(
                        [sys.executable, script_path] + args,
                        capture_output=True,
                        text=True,
                        env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
                        timeout=30,
                    )
                    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                    self.assertEqual(result.stdout, "")
                    lines = result.stderr.splitlines()
                    self.assertEqual(len(lines), 1, result.stderr)
                    self.assertTrue(lines[0].startswith("Error: "), lines[0])
                    self.assertNotIn("usage:", result.stderr.lower())
                    self.assertNotIn("Traceback", result.stderr)
                    self.assertLess(len(lines[0]), 400)

    def test_remaining_sole_help_flag_prints_usage(self):
        for rule, module, script in REMAINING_MODULES:
            script_path = os.path.join(SCRIPTS, script)
            for flag in ("--help", "-h"):
                with self.subTest(script=script, flag=flag):
                    result = subprocess.run(
                        [sys.executable, script_path, flag],
                        capture_output=True,
                        text=True,
                        env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
                        timeout=30,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn("usage:", result.stdout.lower())
                    self.assertNotIn("Traceback", result.stdout + result.stderr)

    def test_remaining_read_only_runs_write_nothing(self):
        repo = self.new_repo()
        self.write(repo, ".github/workflows/ci.yml", "on: [push]\n")
        work = os.path.join(self.base, "remaining-work-%d" % self.count)
        os.makedirs(work, exist_ok=True)
        before = self.snapshot_tree(self.base)
        for rule, module, script in REMAINING_MODULES:
            with self.subTest(script=script):
                result = subprocess.run(
                    [sys.executable, os.path.join(SCRIPTS, script), repo, "--repo-name", "o/r"],
                    cwd=work,
                    capture_output=True,
                    text=True,
                    env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
                    timeout=30,
                )
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertEqual(self.snapshot_tree(self.base), before)

    def test_check_all_still_includes_all_remaining_rules(self):
        repo = self.new_repo()
        self.write(repo, ".github/workflows/ci.yml", "name: ci\non: [push]\n")
        rules = {finding[2] for finding in check_all.check_repo(repo, "o/r")}
        self.assertTrue(
            {"P25", "P37", "P38", "P39", "P41", "P43", "P53"}.issubset(rules),
            rules,
        )


if __name__ == "__main__":
    unittest.main()
