#!/usr/bin/env python3
"""Apply the self-check enable-limit report fix to this branch."""

from pathlib import Path
import shutil


def replace(path, old, new):
    file = Path(path)
    text = file.read_text(encoding="utf-8")
    if old not in text:
        raise SystemExit("missing text in %s" % path)
    file.write_text(text.replace(old, new, 1), encoding="utf-8")


replace(
    "scripts/self_check.py",
    '''def enable_disabled(client, repo, workflows, state, now, skipped=None, limit=MAX_HEALS_PER_RUN):
    """Switch a scheduled workflow back on when GitHub disabled it.

    Stop after `limit` workflows are enabled, so one run stays bounded.
    """
    if limit <= 0:
        return []
    listing = client.get("/repos/%s/actions/workflows?per_page=100" % repo) or {}
    by_file = {item.get("path"): item for item in listing.get("workflows", []) if isinstance(item, dict)}
    healed = []
    for workflow in workflows:
        if len(healed) >= limit:
            break''',
    '''def enable_disabled(client, repo, workflows, state, now, skipped=None, limit=MAX_HEALS_PER_RUN, healed=None):
    """Switch a scheduled workflow back on when GitHub disabled it.

    Stop after `limit` workflows are enabled, so one run stays bounded.
    `healed` is updated in place, so enables done before an API limit are
    kept by the caller.
    """
    if healed is None:
        healed = []
    if limit <= 0:
        return healed
    listing = client.get("/repos/%s/actions/workflows?per_page=100" % repo) or {}
    by_file = {item.get("path"): item for item in listing.get("workflows", []) if isinstance(item, dict)}
    performed = 0
    for workflow in workflows:
        if performed >= limit:
            break''',
)

replace(
    "scripts/self_check.py",
    '''        state["dispatches"][key] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        healed.append({"workflow": workflow["name"], "action": "enable"})
    return healed''',
    '''        state["dispatches"][key] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        healed.append({"workflow": workflow["name"], "action": "enable"})
        performed += 1
    return healed''',
)

replace(
    "scripts/self_check.py",
    '''            report["healed"].extend(enable_disabled(client, args.repo, workflows, state, now, report["skipped"]))''',
    '''            enable_disabled(
                client, args.repo, workflows, state, now, report["skipped"],
                healed=report["healed"],
            )''',
)

shutil.copyfile("scripts/self_check.py", ".github/self-check/self_check.py")

replace(
    "tests/test_self_check.py",
    '''    def __init__(self, runs=None, workflows=None, fail_dispatch=False, fail_rerun=False, fail_enable=False,
                 dispatch_error=None):
        self.calls = []
        self.runs = runs or []
        self.workflows = workflows or []
        self.fail_dispatch = fail_dispatch
        self.fail_rerun = fail_rerun
        self.fail_enable = fail_enable
        self.dispatch_error = dispatch_error''',
    '''    def __init__(self, runs=None, workflows=None, fail_dispatch=False, fail_rerun=False, fail_enable=False,
                 dispatch_error=None, enable_limit_after=None):
        self.calls = []
        self.runs = runs or []
        self.workflows = workflows or []
        self.fail_dispatch = fail_dispatch
        self.fail_rerun = fail_rerun
        self.fail_enable = fail_enable
        self.dispatch_error = dispatch_error
        self.enable_limit_after = enable_limit_after''',
)

replace(
    "tests/test_self_check.py",
    '''    def put(self, path, data=None):
        self.calls.append(("PUT", path))
        if self.fail_enable and path.endswith("/enable"):
            raise self_check.NotFound("HTTP 404 on PUT " + path)
        return {}''',
    '''    def put(self, path, data=None):
        self.calls.append(("PUT", path))
        if (
            self.enable_limit_after is not None
            and path.endswith("/enable")
            and len([call for call in self.calls if call[0] == "PUT"]) > self.enable_limit_after
        ):
            raise self_check.LimitReached("HTTP 429 on PUT " + path)
        if self.fail_enable and path.endswith("/enable"):
            raise self_check.NotFound("HTTP 404 on PUT " + path)
        return {}''',
)

replace(
    "tests/test_self_check.py",
    '''    def test_a_workflow_github_switched_off_is_switched_on(self):''',
    '''    def test_an_enable_api_limit_keeps_enables_done_before_it(self):
        workflows = [
            {
                "name": "workflow %d" % number,
                "file": "workflow-%d.yml" % number,
                "path": ".github/workflows/workflow-%d.yml" % number,
                "cron": "0 0 * * *",
                "period_minutes": 1440,
            }
            for number in range(1, 3)
        ]
        listing = [
            {"id": number, "path": workflow["path"], "state": "disabled_inactivity"}
            for number, workflow in enumerate(workflows, 1)
        ]
        client = FakeClient(workflows=listing, enable_limit_after=1)
        state = {"reruns": {}, "dispatches": {}}
        healed = []
        with self.assertRaises(self_check.LimitReached):
            self_check.enable_disabled(client, REPO, workflows, state, NOW, healed=healed)
        self.assertEqual(healed, [{"workflow": "workflow 1", "action": "enable"}])
        self.assertEqual(len(state["dispatches"]), 1)

    def test_a_workflow_github_switched_off_is_switched_on(self):''',
)

replace(
    "tests/test_self_check.py",
    '''    def test_inside_the_window_it_writes_status_and_heals_nothing(self):''',
    '''    def test_an_enable_api_limit_keeps_earlier_enables_in_status(self):
        folder = os.path.join(self.root, ".github", "workflows")
        for number in (1, 2):
            with open(os.path.join(folder, "extra-%d.yml" % number), "w", encoding="utf-8") as handle:
                handle.write(textwrap.dedent("""
                    name: Extra %d
                    on:
                      schedule:
                        - cron: '0 0 * * *'
                    jobs:
                      a:
                        runs-on: ubuntu-latest
                        steps:
                          - run: echo ok
                    """ % number))
        workflows = [
            {"id": 42, "path": ".github/workflows/heartbeat.yml", "state": "disabled_inactivity"},
            {"id": 43, "path": ".github/workflows/extra-1.yml", "state": "disabled_inactivity"},
            {"id": 44, "path": ".github/workflows/extra-2.yml", "state": "disabled_inactivity"},
        ]
        client = FakeClient(runs=[run()], workflows=workflows, enable_limit_after=1)
        self.assertEqual(self_check.run(self.args(), now=NOW, client=client), 3)
        with open(self.status, encoding="utf-8") as handle:
            payload = json.load(handle)
        self.assertEqual(
            payload["repos"][0]["healed"],
            [{"workflow": "Extra 1", "action": "enable"}],
        )
        with open(self.state, encoding="utf-8") as handle:
            state = json.load(handle)
        self.assertEqual(len(state["dispatches"]), 1)

    def test_inside_the_window_it_writes_status_and_heals_nothing(self):''',
)
