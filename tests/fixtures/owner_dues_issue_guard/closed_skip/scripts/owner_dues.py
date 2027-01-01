"""Failing fixture for P122: skips closed issues, so a closed month can be billed twice."""

MARKER = "owner-dues:%s"


def body_has_marker(body, marker):
    return str(marker or "") in str(body or "")


def find_existing_issue(issues, month, title):
    marker = MARKER % month
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        if str(issue.get("state") or "") == "closed":
            continue
        if str(issue.get("title") or "") == title:
            return issue
        if body_has_marker(issue.get("body"), marker):
            return issue
    return None


def list_issues(client, repo):
    return client.get(
        "/repos/%s/issues?%s" % (repo, {"state": "all", "per_page": 100})
    )
