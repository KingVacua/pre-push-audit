#!/usr/bin/env python3
"""Hardened YAML reader and workflow file helpers for the text validators.

This module is shared by check_workflow_shell.py, check_workflow_commands.py
and check_workflow_git.py. It keeps strict parsing and safe file reads out of
the canonical scripts/check_workflows.py copy that rule P21 pins to StepOne.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import copy
import os
import re
import shlex


MAX_WORKFLOW_BYTES = 1024 * 1024


class WorkflowParseError(ValueError):
    """A workflow uses malformed or unsupported YAML syntax."""


class WorkflowReadError(Exception):
    """A workflow file cannot be read safely."""


def short_text(value, limit=160):
    """Collapse text to one bounded line for a finding message."""
    text = " ".join(str("" if value is None else value).split())
    if len(text) > limit:
        text = text[: max(0, limit - 3)].rstrip() + "..."
    return text


class PlainArgumentParser(argparse.ArgumentParser):
    """Argument parser whose errors can be printed as one plain Error: line."""

    def error(self, message):
        raise ValueError(short_text(message, 240))


class Rec:
    """One meaningful line of YAML."""

    __slots__ = ("indent", "text", "line", "block", "anchor")

    def __init__(self, indent, text, line, block=None, anchor=None):
        self.indent = indent
        self.text = text
        self.line = line
        self.block = block
        self.anchor = anchor


class Doc:
    def __init__(self, data, lines):
        self.data = data
        self.lines = lines

    def line(self, path, default=1):
        p = path
        while True:
            if p in self.lines:
                return self.lines[p]
            if not p:
                return default
            p = p[:-1]


def _strip_comment(text):
    out = []
    quote = None
    index = 0
    while index < len(text):
        ch = text[index]
        if quote == '"':
            out.append(ch)
            if ch == "\\" and index + 1 < len(text):
                out.append(text[index + 1])
                index += 2
                continue
            if ch == '"':
                quote = None
            index += 1
            continue
        if quote == "'":
            out.append(ch)
            if ch == "'":
                if index + 1 < len(text) and text[index + 1] == "'":
                    out.append("'")
                    index += 2
                    continue
                quote = None
            index += 1
            continue
        if ch in "\"'":
            quote = ch
            out.append(ch)
            index += 1
            continue
        if ch == "#":
            break
        out.append(ch)
        index += 1
    return "".join(out).rstrip()


def _split_flow(text):
    parts, buf, quote = [], [], None
    index = 0
    while index < len(text):
        ch = text[index]
        if quote == '"':
            buf.append(ch)
            if ch == "\\" and index + 1 < len(text):
                buf.append(text[index + 1])
                index += 2
                continue
            if ch == '"':
                quote = None
            index += 1
            continue
        if quote == "'":
            buf.append(ch)
            if ch == "'":
                if index + 1 < len(text) and text[index + 1] == "'":
                    buf.append("'")
                    index += 2
                    continue
                quote = None
            index += 1
            continue
        if ch in "\"'":
            quote = ch
            buf.append(ch)
        elif ch == ",":
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
        index += 1
    if "".join(buf).strip():
        parts.append("".join(buf))
    return [p.strip() for p in parts]


ANCHOR_TOKEN_RE = re.compile(r"^&([A-Za-z0-9_.-]+)(?:\s+(.*))?$")
ALIAS_TOKEN_RE = re.compile(r"^\*([A-Za-z0-9_.-]+)$")


def _unquote_double(body):
    escapes = {
        "0": "\0",
        "a": "\a",
        "b": "\b",
        "t": "\t",
        "n": "\n",
        "v": "\v",
        "f": "\f",
        "r": "\r",
        "e": "\x1b",
        " ": " ",
        '"': '"',
        "/": "/",
        "\\": "\\",
    }
    out = []
    index = 0
    while index < len(body):
        ch = body[index]
        if ch == "\\" and index + 1 < len(body):
            nxt = body[index + 1]
            if nxt in escapes:
                out.append(escapes[nxt])
                index += 2
                continue
            if nxt == "u" and index + 6 <= len(body):
                try:
                    out.append(chr(int(body[index + 2:index + 6], 16)))
                    index += 6
                    continue
                except ValueError:
                    pass
            if nxt == "U" and index + 10 <= len(body):
                try:
                    out.append(chr(int(body[index + 2:index + 10], 16)))
                    index += 10
                    continue
                except (ValueError, OverflowError):
                    pass
            out.append(ch)
            index += 1
            continue
        out.append(ch)
        index += 1
    return "".join(out)


def _validate_quoted(text, line, strict):
    if not text:
        return
    if text[0] in "\"'":
        quote = text[0]
        index = 1
        while index < len(text):
            ch = text[index]
            if quote == '"' and ch == "\\":
                index += 2
                continue
            if ch == quote:
                if quote == "'" and index + 1 < len(text) and text[index + 1] == "'":
                    index += 2
                    continue
                if strict and text[index + 1:].strip():
                    raise WorkflowParseError(
                        "unexpected text after quoted scalar on line %d" % line
                    )
                return
            index += 1
        if strict:
            raise WorkflowParseError("unclosed quoted scalar on line %d" % line)


def _validate_flow(text, line, strict):
    if not strict or not text or text[0] not in "[{":
        return
    stack = []
    quote = None
    index = 0
    while index < len(text):
        ch = text[index]
        if quote:
            if quote == '"' and ch == "\\":
                index += 2
                continue
            if ch == quote:
                if quote == "'" and index + 1 < len(text) and text[index + 1] == "'":
                    index += 2
                    continue
                quote = None
            index += 1
            continue
        if ch in "\"'":
            quote = ch
        elif ch in "[{":
            stack.append(ch)
        elif ch in "]}":
            wanted = "[" if ch == "]" else "{"
            if not stack or stack[-1] != wanted:
                raise WorkflowParseError(
                    "unmatched `%s` in flow collection on line %d" % (ch, line)
                )
            stack.pop()
        index += 1
    if quote:
        raise WorkflowParseError("unclosed quoted scalar on line %d" % line)
    if stack:
        raise WorkflowParseError("unclosed flow collection on line %d" % line)


def _flow_balance(text):
    """Return the number of open flow collections or quotes in text."""
    stack = []
    quote = None
    index = 0
    while index < len(text):
        ch = text[index]
        if quote:
            if quote == '"' and ch == "\\":
                index += 2
                continue
            if ch == quote:
                if quote == "'" and index + 1 < len(text) and text[index + 1] == "'":
                    index += 2
                    continue
                quote = None
            index += 1
            continue
        if ch in "\"'":
            quote = ch
        elif ch in "[{":
            stack.append(ch)
        elif ch in "]}":
            wanted = "[" if ch == "]" else "{"
            if stack and stack[-1] == wanted:
                stack.pop()
            else:
                stack.append(ch)
        index += 1
    return len(stack) + (1 if quote else 0)


def _flow_tail(content):
    """Return the flow collection value at the end of a line, or an empty string."""
    stripped = content.strip()
    if stripped.startswith("-") and (len(stripped) == 1 or stripped[1].isspace()):
        item = stripped[1:].lstrip()
        if item[:1] in ("[", "{"):
            return item
        match = re.match(r"^[^:]+:(?:[ ](.*))?$", item)
        if match and match.group(1):
            rest = match.group(1).strip()
            if rest[:1] in ("[", "{"):
                return rest
        return ""
    match = re.match(r"^[^:]+:(?:[ ](.*))?$", stripped)
    if match:
        rest = (match.group(1) or "").strip()
        if rest[:1] in ("[", "{"):
            return rest
    if stripped[:1] in ("[", "{"):
        return stripped
    return ""


def _scalar_continuation(content, indent):
    """Return the indent whose deeper lines continue a scalar value."""
    stripped = content.strip()
    if stripped.startswith("-") and (len(stripped) == 1 or stripped[1].isspace()):
        item = stripped[1:].lstrip()
        if not item or item[:1] in ("[", "{"):
            return None
        match = re.match(r"^([^:]+):(?:[ ](.*))?$", item)
        if match:
            rest = match.group(2)
            if rest is None or not rest.strip() or rest.strip()[:1] in ("|", ">", "&"):
                return None
            return indent + 2
        return indent
    match = re.match(r"^([^:]+):(?:[ ](.*))?$", stripped)
    if match:
        rest = match.group(2)
        if rest is None or not rest.strip() or rest.strip()[:1] in ("|", ">", "&"):
            return None
        return indent
    return None


def _split_mapping_pair(text):
    """Split one flow mapping entry on its first top-level colon."""
    quote = None
    depth = 0
    index = 0
    while index < len(text):
        ch = text[index]
        if quote:
            if quote == '"' and ch == "\\":
                index += 2
                continue
            if ch == quote:
                if quote == "'" and index + 1 < len(text) and text[index + 1] == "'":
                    index += 2
                    continue
                quote = None
            index += 1
            continue
        if ch in "\"'":
            quote = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth = max(0, depth - 1)
        elif ch == ":" and depth == 0:
            return text[:index].strip(), text[index + 1:].strip()
        index += 1
    return None


def _parse_flow_map(text, anchors, line, strict):
    """Parse one flow mapping such as `{python: '3.15'}`."""
    inner = text[1:-1].strip()
    if not inner:
        return {}
    result = {}
    for part in _split_flow(inner):
        part = part.strip()
        if not part:
            continue
        pair = _split_mapping_pair(part)
        if pair is None:
            if strict:
                raise WorkflowParseError(
                    "flow mapping entry on line %d has no key and value" % line
                )
            continue
        raw_key, raw_value = pair
        if not raw_key:
            if strict:
                raise WorkflowParseError("empty key in flow mapping on line %d" % line)
            continue
        key = _scalar(raw_key, anchors, line, strict)
        value = _scalar(raw_value, anchors, line, strict) if raw_value else None
        result[str(key)] = value
    return result


def flow_root_state(text):
    """Return (is_flow_root, problem) for a flow-style root document."""
    for line in text.replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not stripped.startswith(("{", "[")):
            return False, None
        break
    else:
        return False, None
    body = text.strip()
    try:
        _validate_flow(body, 1, True)
    except Exception as error:  # noqa: BLE001 - report the syntax problem plainly
        return True, short_text(error)
    if body.count("{") != body.count("}") or body.count("[") != body.count("]"):
        return True, "unbalanced flow-style root on line 1"
    return True, None


def _scalar(text, anchors=None, line=0, strict=False):
    t = text.strip()
    _validate_quoted(t, line, strict)
    _validate_flow(t, line, strict)
    if anchors is not None:
        alias = ALIAS_TOKEN_RE.match(t)
        if alias:
            name = alias.group(1)
            if name not in anchors:
                raise WorkflowParseError(
                    "unknown YAML alias *%s on line %d" % (short_text(name, 40), line)
                )
            return copy.deepcopy(anchors[name])
        anchor = ANCHOR_TOKEN_RE.match(t)
        if anchor:
            name, rest = anchor.group(1), anchor.group(2)
            if rest is None or not rest.strip():
                raise WorkflowParseError(
                    "YAML anchor &%s on line %d has no value"
                    % (short_text(name, 40), line)
                )
            value = _scalar(rest, anchors, line, strict)
            anchors[name] = copy.deepcopy(value)
            return value
    if t.startswith("{") and t.endswith("}"):
        return _parse_flow_map(t, anchors if anchors is not None else {}, line, strict)
    if t.startswith("[") and t.endswith("]"):
        inner = t[1:-1].strip()
        return [] if not inner else [_scalar(p, anchors, line, strict) for p in _split_flow(inner)]
    if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'":
        body = t[1:-1]
        if t[0] == "'":
            return body.replace("''", "'")
        return _unquote_double(body)
    return t


def _parse_map(recs, idx, indent, path, lines, anchors, strict=False):
    result = {}
    while idx < len(recs) and recs[idx].indent == indent and not (
        recs[idx].text == "-" or recs[idx].text.startswith("- ")
    ):
        rec = recs[idx]
        m = re.match(r"^([^:]+):(?:[ ](.*))?$", rec.text)
        if not m:
            if not strict and indent == 0:
                # check_workflow_yaml reports stray top-level text as its own
                # finding; other top-level keys can still be read.
                idx += 1
                continue
            if not strict:
                idx += 1
                continue
            raise WorkflowParseError(
                "line %d is not a valid mapping entry" % rec.line
            )
        key = m.group(1).strip().strip("\"'")
        rest = m.group(2)
        lines[path + (key,)] = rec.line
        if rec.block is not None:
            if rec.anchor:
                anchors[rec.anchor] = copy.deepcopy(rec.block)
            result[key] = rec.block
            lines[path + (key, "#block")] = rec.line + 1
            idx += 1
            continue
        # An anchor can label a nested block: `steps: &steps`.
        anchor_name = None
        if rest is not None:
            anchor = re.fullmatch(r"&([A-Za-z0-9_.-]+)", rest.strip())
            if anchor:
                anchor_name = anchor.group(1)
        has_child = idx + 1 < len(recs) and (
            recs[idx + 1].indent > indent
            or (
                recs[idx + 1].indent == indent
                and (recs[idx + 1].text == "-" or recs[idx + 1].text.startswith("- "))
            )
        )
        if anchor_name is not None and has_child:
            child, idx = _parse_block(
                recs, idx + 1, recs[idx + 1].indent, path + (key,), lines, anchors, strict
            )
            anchors[anchor_name] = copy.deepcopy(child)
            result[key] = child
            continue
        if anchor_name is not None:
            if strict:
                raise WorkflowParseError(
                    "YAML anchor &%s on line %d has no value"
                    % (short_text(anchor_name, 40), rec.line)
                )
            result[key] = rest
            idx += 1
            continue
        if rest is None or rest.strip() == "":
            # A block sequence can start at the same indent as its key:
            #
            #     branches:
            #     - main
            # A plain scalar can also start on the next indented line:
            #
            #     run:
            #       echo ok
            if has_child:
                nxt = recs[idx + 1]
                plain_child = (
                    nxt.indent > indent
                    and not (nxt.text == "-" or nxt.text.startswith("- "))
                    and not re.match(r"^[^:]+:(?:[ ].*)?$", nxt.text)
                )
                if plain_child:
                    parts = []
                    j = idx + 1
                    while j < len(recs) and recs[j].indent > indent:
                        if recs[j].text == "-" or recs[j].text.startswith("- "):
                            break
                        parts.append(recs[j].text)
                        j += 1
                    result[key] = " ".join(parts) if parts else None
                    idx = j
                else:
                    child, idx = _parse_block(
                        recs, idx + 1, recs[idx + 1].indent, path + (key,), lines, anchors, strict
                    )
                    result[key] = child
            else:
                result[key] = None
                idx += 1
            continue
        result[key] = _scalar(rest, anchors, rec.line, strict)
        idx += 1
    return result, idx


def _parse_list(recs, idx, indent, path, lines, anchors, strict=False):
    result = []
    while idx < len(recs) and recs[idx].indent == indent and recs[idx].text.startswith("-"):
        rec = recs[idx]
        item_path = path + (len(result),)
        text = rec.text[1:].lstrip()
        lines[item_path] = rec.line
        if text == "":
            if idx + 1 < len(recs) and recs[idx + 1].indent > indent:
                child, idx = _parse_block(
                    recs, idx + 1, recs[idx + 1].indent, item_path, lines, anchors, strict
                )
                result.append(child)
            else:
                result.append(None)
                idx += 1
            continue
        anchor_only = re.fullmatch(r"&([A-Za-z0-9_.-]+)", text)
        if anchor_only and idx + 1 < len(recs) and recs[idx + 1].indent > indent:
            child, idx = _parse_block(
                recs, idx + 1, recs[idx + 1].indent, item_path, lines, anchors, strict
            )
            anchors[anchor_only.group(1)] = copy.deepcopy(child)
            result.append(child)
            continue
        if anchor_only and strict:
            raise WorkflowParseError(
                "YAML anchor &%s on line %d has no value"
                % (short_text(anchor_only.group(1), 40), rec.line)
            )
        if text[:1] not in ("[", "{") and re.match(r"^[^:]+:(?:[ ].*)?$", text):
            # A list item that starts a mapping: `- name: value`.
            recs[idx] = Rec(indent + 2, text, rec.line, rec.block, rec.anchor)
            child, idx = _parse_map(
                recs, idx, indent + 2, item_path, lines, anchors, strict
            )
            result.append(child)
            continue
        result.append(_scalar(text, anchors, rec.line, strict))
        idx += 1
    return result, idx


def _parse_block(recs, idx, indent, path, lines, anchors, strict=False):
    if idx >= len(recs):
        return None, idx
    if recs[idx].text == "-" or recs[idx].text.startswith("- "):
        return _parse_list(recs, idx, indent, path, lines, anchors, strict)
    return _parse_map(recs, idx, indent, path, lines, anchors, strict)


def load_yaml(text, strict=False):
    text = str(text)
    raw = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    recs = []
    i = 0
    while i < len(raw):
        raw_line = raw[i]
        stripped_line = raw_line.strip()
        if not stripped_line or stripped_line.startswith("#"):
            i += 1
            continue
        if stripped_line in ("---", "..."):
            i += 1
            continue
        leading = raw_line[: len(raw_line) - len(raw_line.lstrip(" \t"))]
        if "\t" in leading:
            raise WorkflowParseError(
                "tab indentation on line %d; YAML indentation must use spaces"
                % (i + 1)
            )
        if not recs and stripped_line.startswith(("{", "[")):
            raise WorkflowParseError(
                "flow-style root mapping on line %d is not supported" % (i + 1)
            )
        line = _strip_comment(raw_line)
        if not line.strip():
            i += 1
            continue
        indent = len(line) - len(line.lstrip(" "))
        content = line.strip()
        lineno = i + 1
        marker = None
        anchor = None
        m = re.search(
            r":\s*(?:&([A-Za-z0-9_.-]+)\s+)?([|>])(?:[+-]?[1-9]|[1-9][+-]?|[+-])?\s*$",
            content,
        )
        if m is None:
            m = re.match(
                r"^-[ ]*(?:&([A-Za-z0-9_.-]+)\s+)?([|>])(?:[+-]?[1-9]|[1-9][+-]?|[+-])?\s*$",
                content,
            )
        if m is not None:
            anchor = m.group(1)
            marker = m.group(2)
            body = []
            j = i + 1
            base = None
            while j < len(raw):
                nxt = raw[j]
                if not nxt.strip():
                    body.append("")
                    j += 1
                    continue
                ind = len(nxt) - len(nxt.lstrip(" "))
                if ind <= indent:
                    break
                if base is None:
                    base = ind
                body.append(nxt[base:] if ind >= base else nxt.lstrip(" "))
                j += 1
            while body and not body[-1].strip():
                body.pop()
            if marker == ">":
                block = " ".join(b.strip() for b in body if b.strip())
            else:
                block = "\n".join(body)
            recs.append(Rec(indent, content, lineno, block + "\n", anchor))
            i = j
            continue
        flow_joined = False
        tail = _flow_tail(content)
        if tail and _flow_balance(tail) > 0:
            parts = [content]
            j = i + 1
            while j < len(raw) and _flow_balance(" ".join(parts)) > 0:
                piece = _strip_comment(raw[j]).strip()
                if piece:
                    parts.append(piece)
                j += 1
            content = " ".join(parts)
            i = j - 1
            flow_joined = True
        if not flow_joined:
            effective_indent = _scalar_continuation(content, indent)
            if effective_indent is not None:
                parts = [content]
                j = i + 1
                while j < len(raw):
                    raw_piece = _strip_comment(raw[j])
                    piece = raw_piece.strip()
                    if not piece:
                        j += 1
                        continue
                    piece_indent = len(raw_piece) - len(raw_piece.lstrip(" "))
                    if piece_indent <= effective_indent:
                        break
                    if piece == "-" or piece.startswith("- ") or re.match(
                        r"^[^:]+:(?:[ ].*)?$", piece
                    ):
                        break
                    parts.append(piece)
                    j += 1
                if len(parts) > 1:
                    content = " ".join(parts)
                    i = j - 1
        recs.append(Rec(indent, content, lineno))
        i += 1

    lines = {}
    if not recs:
        return Doc({}, lines)
    anchors = {}
    data, end = _parse_block(recs, 0, recs[0].indent, (), lines, anchors, strict)
    if strict and end < len(recs):
        raise WorkflowParseError(
            "unexpected indentation or content on line %d" % recs[end].line
        )
    return Doc(data if isinstance(data, dict) else {}, lines)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def steps_of(doc):
    """Yield (job_name, index, step, path) for every step of every job."""
    jobs = doc.data.get("jobs") or {}
    if not isinstance(jobs, dict):
        return
    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            continue
        steps = job.get("steps") or []
        if not isinstance(steps, list):
            continue
        for index, step in enumerate(steps):
            if isinstance(step, dict):
                yield job_name, index, step, ("jobs", job_name, "steps", index)


def run_text(step):
    value = step.get("run")
    return value if isinstance(value, str) else ""


def step_text(doc, path):
    node = doc.data
    try:
        for key in path:
            node = node[key]
    except (KeyError, IndexError, TypeError):
        return ""
    return node if isinstance(node, str) else ""


def line_in_block(doc, path, needle):
    """Line inside a `run:` block that holds `needle`."""
    start = doc.line(path + ("#block",)) if (path + ("#block",)) in doc.lines else doc.line(path)
    block = step_text(doc, path)
    if not block:
        return doc.line(path)
    for offset, line in enumerate(block.split("\n")):
        if needle in line:
            return start + offset
    return start


def shell_tokens(text):
    try:
        return shlex.split(text, comments=True)
    except ValueError:
        return text.split()


def _inside(root_real, target_real):
    try:
        return os.path.commonpath([root_real, target_real]) == root_real
    except ValueError:
        return False


def workflow_scan(root):
    """Return (workflow paths, (relative path, problem) pairs) without leaving root."""
    root = os.path.abspath(root)
    root_real = os.path.realpath(root)
    base = os.path.join(root, ".github", "workflows")
    base_rel = ".github/workflows"
    if not os.path.lexists(base):
        return [], []
    try:
        base_real = os.path.realpath(base)
        if not _inside(root_real, base_real):
            return [], [
                (
                    base_rel,
                    "workflows folder is a symlink or resolves outside the repository; "
                    "refusing to read it.",
                )
            ]
        if not os.path.isdir(base):
            return [], [
                (base_rel, "workflows folder cannot be read because it is not a directory.")
            ]
        names = sorted(os.listdir(base))
    except OSError as error:
        return [], [
            (
                base_rel,
                "workflows folder cannot be read (%s)." % (error.strerror or error),
            )
        ]
    paths = []
    problems = []
    for name in names:
        if not name.endswith((".yml", ".yaml")):
            continue
        path = os.path.join(base, name)
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        if not _inside(root_real, os.path.realpath(path)):
            problems.append(
                (
                    rel,
                    "workflow is a symlink or resolves outside the repository; "
                    "refusing to read it.",
                )
            )
            continue
        paths.append(path)
    return paths, problems


def read_workflow_file(path):
    """Read one workflow with a size cap and plain error messages."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_WORKFLOW_BYTES + 1)
    except OSError as error:
        raise WorkflowReadError("cannot be read (%s)." % (error.strerror or error))
    if len(raw) > MAX_WORKFLOW_BYTES:
        size = len(raw)
        try:
            size = os.path.getsize(path)
        except OSError:
            pass
        raise WorkflowReadError(
            "is %d bytes, larger than the %d-byte size limit; refusing to read it."
            % (size, MAX_WORKFLOW_BYTES)
        )
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise WorkflowReadError("is not valid UTF-8 text.")


def workflow_structure_problem(doc):
    """Return a plain problem when jobs or steps cannot be checked safely."""
    data = doc.data if isinstance(doc.data, dict) else {}
    if not data:
        return "workflow is empty or has no `jobs:` mapping"
    if "jobs" not in data or data.get("jobs") is None:
        return "workflow has no `jobs:` mapping"
    jobs = data.get("jobs")
    if not isinstance(jobs, dict) or not jobs:
        return "workflow `jobs:` is not a non-empty mapping"
    for job_name, job in jobs.items():
        shown = short_text(job_name, 60) or "unnamed"
        if not isinstance(job, dict):
            return "workflow job `%s` is not a mapping" % shown
        has_uses = isinstance(job.get("uses"), str) and bool(job.get("uses").strip())
        steps = job.get("steps")
        if steps is None or steps == []:
            if has_uses and "steps" not in job:
                continue
            return "workflow job `%s` has no steps" % shown
        if not isinstance(steps, list):
            return "workflow job `%s` has a `steps` value that is not a list" % shown
        for step in steps:
            if not isinstance(step, dict):
                return "workflow job `%s` has a step that is not a mapping" % shown
            if not step or not (step.get("run") or step.get("uses")):
                return "workflow job `%s` has an empty step" % shown
    return None
