def _state_finding(line, message):
    return _finding(line, "low", "Workflow state needs attention", "x", "y")


def _state_findings(files):
    raw = check_workflow_state.check_findings("", "")
    return raw
