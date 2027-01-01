class WorkflowParseError(ValueError):
    pass


def _validate_quoted(text, line, strict):
    if strict:
        raise WorkflowParseError("quoted")


def _validate_flow(text, line, strict):
    if strict:
        raise WorkflowParseError("flow")


def _flow_balance(text):
    return 0


def _flow_tail(content):
    return ""


def _scalar_continuation(content, indent):
    return None


def _split_mapping_pair(text):
    return None


def _parse_flow_map(text, anchors, line, strict):
    _split_mapping_pair(text)
    _scalar(text)
    return {}


def _scalar(text, anchors=None, line=0, strict=False):
    _validate_quoted(text, line, strict)
    _validate_flow(text, line, strict)
    return text


def _parse_map(recs, idx, indent, path, lines, anchors, strict=False):
    plain_child = True
    joined = " ".join([])
    return {}, idx


def load_yaml(text, strict=False):
    tail = ""
    _flow_balance(tail)
    _scalar_continuation(text, 0)
    pattern = r":\s*(?:&([A-Za-z0-9_.-]+)\s+)?([|>])\s*$"
    return {}
