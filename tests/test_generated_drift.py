"""Tests for rule P119: generated CI fix data drift from the knowledge note (K-199)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402
import check_generated_drift as guard  # noqa: E402
import knowledge_check  # noqa: E402

FIXTURES = os.path.join(ROOT, "tests", "fixtures", "generated_drift")
REPO = "KingVacua/example"

FAULT_FIXTURES = {
    "missing_entry": ("K-3", "no data entry"),
    "missing_state": ("K-3", "no rule"),
    "extra_entry": ("K-4", "has no rule"),
    "duplicate_id": ("K-2", "duplicate id"),
    "gap": ("K-3", "gap in the numbering"),
    "title_mismatch": ("K-2", "title"),
    "runbook_title_mismatch": ("K-2", "title in docs/RUNBOOK.md"),
}


def fixture(name):
    return os.path.join(FIXTURES, name)


class GeneratedDriftP119Test(unittest.TestCase):
    def test_clean_fixture_passes_and_prints_compared_range(self):
        report = guard.check_report(fixture("clean"), REPO)
        self.assertEqual(report["findings"], [])
        summary = "\n".join(report["summary"])
        self.assertIn("Source: plans/knowledge/ci-causes.md", summary)
        self.assertIn("rule range K-1..K-3; 3 rules", summary)
        self.assertIn("app/data/ci_fixes.json", summary)
        self.assertIn("app/data/ci_fixes_state.json", summary)
        self.assertIn("docs/RUNBOOK.md <- plans/knowledge/ci-causes.md", summary)
        self.assertIn("not checked automatically", summary)

    def test_each_drift_fixture_fails_with_its_id_and_reason(self):
        for name, (rule_id, expected) in FAULT_FIXTURES.items():
            with self.subTest(fixture=name):
                findings = guard.check_findings(fixture(name), REPO)
                self.assertTrue(findings, "%s must fail" % name)
                matching = [
                    item
                    for item in findings
                    if rule_id in item[3] and expected in item[3]
                ]
                self.assertTrue(
                    matching,
                    "%s must name %s and %r: %s"
                    % (name, rule_id, expected, "\n".join(item[3] for item in findings)),
                )
                for label, line, rule, message in findings:
                    self.assertTrue(label.startswith(REPO + "/"), label)
                    self.assertGreaterEqual(line, 1)
                    self.assertEqual(rule, "P119")
                    self.assertIn("K-199", message)

    def test_cli_check_fails_on_a_fault_and_passes_clean(self):
        result = subprocess.run(
            [
                sys.executable,
                os.path.join(ROOT, "scripts", "check_generated_drift.py"),
                fixture("title_mismatch"),
                "--repo-name",
                REPO,
                "--check",
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("P119", result.stdout)
        self.assertIn("K-2", result.stdout)
        self.assertIn("rule range K-1..K-3", result.stdout)
        clean = subprocess.run(
            [
                sys.executable,
                os.path.join(ROOT, "scripts", "check_generated_drift.py"),
                fixture("clean"),
                "--repo-name",
                REPO,
                "--check",
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
        self.assertIn("Compared pairs:", clean.stdout)
        self.assertIn("0 findings", clean.stdout)

    def test_missing_generated_file_fails_closed_when_pair_is_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "repo")
            shutil.copytree(fixture("clean"), target)
            os.remove(os.path.join(target, "app", "data", "ci_fixes_state.json"))
            findings = guard.check_findings(target, REPO)
            text = "\n".join(item[3] for item in findings)
            self.assertIn("app/data/ci_fixes_state.json is missing", text)
            self.assertIn("K-199", text)

    def test_app_data_note_path_is_used_when_plans_note_is_absent(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "repo")
            shutil.copytree(fixture("clean"), target)
            source = os.path.join(target, "plans", "knowledge", "ci-causes.md")
            data = os.path.join(target, "app", "data")
            shutil.move(source, os.path.join(data, "ci-causes.md"))
            shutil.rmtree(os.path.join(target, "plans"))
            report = guard.check_report(target, REPO)
            self.assertEqual(report["findings"], [])
            self.assertEqual(report["source"], "app/data/ci-causes.md")
            summary = "\n".join(report["summary"])
            self.assertIn("Source: app/data/ci-causes.md (rule range K-1..K-3", summary)
            self.assertIn("app/data/ci_fixes.json", summary)

    def test_generator_title_transform_is_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "repo")
            shutil.copytree(fixture("clean"), target)
            scripts = os.path.join(target, "scripts")
            os.makedirs(scripts)
            with open(os.path.join(scripts, "build_ci_fixes.py"), "w", encoding="utf-8") as handle:
                handle.write(
                    "def build_entries(markdown):\n"
                    "    entries = []\n"
                    "    for line in markdown.splitlines():\n"
                    "        if not line.startswith('## '):\n"
                    "            continue\n"
                    "        rid = 'K-' + line.split('(K-')[1].split(')')[0]\n"
                    "        title = line.split(' - ', 1)[1].rsplit(' (K-', 1)[0]\n"
                    "        entries.append({'id': rid, 'title': 'GitHub Actions: ' + title})\n"
                    "    return entries\n"
                )
            json_path = os.path.join(target, "app", "data", "ci_fixes.json")
            with open(json_path, encoding="utf-8") as handle:
                data = json.load(handle)
            for entry in data["entries"]:
                entry["title"] = "GitHub Actions: " + entry["title"]
            with open(json_path, "w", encoding="utf-8") as handle:
                json.dump(data, handle, indent=2)
            self.assertEqual(guard.check_findings(target, REPO), [])

    def test_note_without_generated_targets_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "repo")
            os.makedirs(os.path.join(target, "plans", "knowledge"))
            shutil.copy(
                os.path.join(fixture("clean"), "plans", "knowledge", "ci-causes.md"),
                os.path.join(target, "plans", "knowledge", "ci-causes.md"),
            )
            note = os.path.join(target, "plans", "knowledge", "ci-causes.md")
            with open(note, "a", encoding="utf-8") as handle:
                handle.write("\n## 2026-01-04 - A gap without data (K-5) - KingVacua/example\n")
            report = guard.check_report(target, REPO)
            self.assertEqual(report["findings"], [])
            self.assertIn("Compared pairs: none present", "\n".join(report["summary"]))

    def test_external_app_data_note_gaps_are_not_drift_findings(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "repo")
            shutil.copytree(fixture("gap"), target)
            os.remove(os.path.join(target, "docs", "RUNBOOK.md"))
            note = os.path.join(target, "plans", "knowledge", "ci-causes.md")
            os.makedirs(os.path.join(target, "app", "data"), exist_ok=True)
            shutil.move(note, os.path.join(target, "app", "data", "ci-causes.md"))
            findings = guard.check_findings(target, "KingVacua/vacua-site")
            self.assertEqual(findings, [], findings)
            report = guard.check_report(target, "KingVacua/vacua-site")
            self.assertEqual(report["source"], "app/data/ci-causes.md")

    def test_this_repo_is_clean_and_reports_range(self):
        report = guard.check_report(ROOT, "KingVacua/pre-push-audit")
        self.assertEqual(report["findings"], [], "\n".join(item[3] for item in report["findings"]))
        self.assertEqual(report["source"], "plans/knowledge/ci-causes.md")
        self.assertEqual(report["source_range"], (1, 212))
        summary = "\n".join(report["summary"])
        self.assertIn("rule range K-1..K-212", summary)
        self.assertIn("docs/RUNBOOK.md <- plans/knowledge/ci-causes.md", summary)

    def test_wired_into_check_all_knowledge_workflow_and_readme(self):
        self.assertIn(("P119", "check_generated_drift.py"), check_all.RULE_SCRIPTS)
        self.assertEqual(knowledge_check.RULE_SCRIPT_DEFAULTS.get(119), "check_generated_drift")
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as handle:
            readme = handle.read()
        self.assertIn("| P119 |", readme)
        self.assertIn("check_generated_drift.py", readme)
        with open(
            os.path.join(ROOT, ".github", "workflows", "pre-push-audit.yml"),
            encoding="utf-8",
        ) as handle:
            workflow = handle.read()
        self.assertIn("python3 scripts/check_generated_drift.py", workflow)
        self.assertLess(
            workflow.index("python3 scripts/check_generated_drift.py"),
            workflow.index("Run audit gates"),
        )

    def test_check_all_reports_p119_on_a_fault_fixture(self):
        findings = check_all.check_repo(fixture("title_mismatch"), REPO)
        p119 = [item for item in findings if item[2] == "P119"]
        self.assertTrue(p119, findings)
        self.assertTrue(any("K-2" in item[3] and "title" in item[3] for item in p119))


if __name__ == "__main__":
    unittest.main()
