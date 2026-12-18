#!/usr/bin/env python3
"""Reject workflow commands that call this repo's scripts with bad arguments (rule P38).

The checker reads every `.github/workflows/*.yml` file and finds commands that
run a script under `scripts/` with `python3`. It reads that script's `argparse`
parser and checks the command's options, subcommand and positionals. It fails
when argparse would reject or misread the command:

- a top-level option appears after a subcommand and the subcommand does not
  accept it (K-18);
- an unknown option is given;
- a value-taking option has no value;
- a required option or positional is missing;
- too many positional arguments are given;
- an unknown subcommand is named.

Booleans and value flags pass in any order because argparse accepts them in any
order. Scripts whose parser cannot be read safely are left alone; the checker
never guesses. Commands that use a shell array expansion (`${args[@]}`), a
command substitution or a glob are left alone because their argument list is
not fixed in the workflow file.

Usage:
    python3 scripts/check_workflow_arguments.py <repo-root> [--repo-name owner/name]
    python3 scripts/check_workflow_arguments.py <repo-root> --clones clones

With `--clones DIR` the script also checks every repository in the repo
contract (`contract/contract.json` by default) that has a checkout in DIR.

Output: one line per finding, `repo/file.yml:line: P38 what is wrong and how to
fix it`, then a count. Exit 1 when there are findings or the check itself
fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shlex
import sys

import workflow_text as check_workflows

RULE = "P38"
CAUSE = "K-18"
CONTRACT = os.path.join("contract", "contract.json")
PYTHON_RE = re.compile(r"^python(?:\d+(?:\.\d+)?)?$")
SCRIPT_RE = re.compile(r"^(?:\./|\$PWD/)?(scripts/[A-Za-z0-9_.-]+\.py)$")
ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
NEGATIVE_NUMBER_RE = re.compile(r"^-\d+(?:\.\d+)?$")
ZERO_VALUE_ACTIONS = {
    "store_true",
    "store_false",
    "store_const",
    "append_const",
    "count",
    "help",
    "version",
    "BooleanOptionalAction",
}


class Unsupported(Exception):
    """The script parser uses a form this checker cannot read safely."""


class Skip(Exception):
    """The command's argument list is not fixed, so do not judge it."""


class ParserModel:
    def __init__(self, add_help=True):
        self.options = {}
        if add_help:
            help_spec = {
                "mode": "none",
                "count": 0,
                "required": False,
                "help": True,
            }
            self.options["-h"] = help_spec
            self.options["--help"] = help_spec
        self.positionals = []
        self.subcommands = {}
        self.has_subparsers = False
        self.subparsers_required = False


def label_of(rel, repo_name):
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def finding_tuple(rel, line, message, repo_name):
    return (label_of(rel, repo_name), int(line), RULE, message)


def finding(rel, line, message, repo_name):
    label, number, rule, text = finding_tuple(rel, line, message, repo_name)
    return "%s:%d: %s %s" % (label, number, rule, text)


def failed(error):
    return (
        "checker:1: %s the check itself failed (%s: %s). A run that fails is not a "
        "clean run. Read the log and fix scripts/check_workflow_arguments.py."
        % (RULE, type(error).__name__, error)
    )


# --------------------------------------------------------------------------- #
# Read one script's argparse setup
# --------------------------------------------------------------------------- #


def _literal(node):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        if node.value.id == "argparse":
            return "argparse." + node.attr
    if isinstance(node, ast.Name) and node.id in ("True", "False", "None"):
        return {"True": True, "False": False, "None": None}[node.id]
    raise Unsupported("non-literal parser value")


def _conditional(parents, node):
    current = parents.get(node)
    while current is not None and not isinstance(
        current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module)
    ):
        if isinstance(
            current,
            (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.With, ast.AsyncWith),
        ):
            return True
        current = parents.get(current)
    return False


def _call_value_mode(action, nargs):
    if action in ZERO_VALUE_ACTIONS:
        return ("none", 0)
    if action in ("store", "append", "extend"):
        if nargs is None:
            return ("one", 1)
        if nargs == "?":
            return ("optional", 1)
        if nargs == "*":
            return ("many", 0)
        if nargs == "+":
            return ("many", 1)
        if isinstance(nargs, int) and not isinstance(nargs, bool):
            return ("fixed", nargs)
        raise Unsupported("unsupported option nargs")
    raise Unsupported("unsupported argparse action")


def _add_argument(model, call):
    arg_names = []
    for arg in call.args:
        value = _literal(arg)
        if not isinstance(value, str):
            raise Unsupported("non-string add_argument name")
        arg_names.append(value)
    flags = [name for name in arg_names if name.startswith("-") and name != "-"]
    plain = [name for name in arg_names if not (name.startswith("-") and name != "-")]
    if flags and plain:
        raise Unsupported("mixed positional and optional add_argument")

    action = "store"
    nargs = None
    required = False
    for keyword in call.keywords:
        if keyword.arg is None:
            raise Unsupported("**kwargs in add_argument")
        if keyword.arg == "action":
            action = _literal(keyword.value)
            if action == "argparse.BooleanOptionalAction":
                action = "BooleanOptionalAction"
            if not isinstance(action, str):
                raise Unsupported("non-literal action")
        elif keyword.arg == "nargs":
            nargs = _literal(keyword.value)
            if isinstance(nargs, str) and nargs.startswith("argparse."):
                raise Unsupported("unsupported argparse nargs constant")
        elif keyword.arg == "required":
            required = _literal(keyword.value)
            if not isinstance(required, bool):
                raise Unsupported("non-boolean required")
    if action is None:
        raise Unsupported("unsupported action")

    if flags:
        mode, count = _call_value_mode(action, nargs)
        names = list(flags)
        if action == "BooleanOptionalAction":
            for name in flags:
                if name.startswith("--"):
                    names.append("--no-" + name[2:])
        spec = {"mode": mode, "count": count, "required": required}
        for flag in names:
            model.options[flag] = spec
        return

    if not plain:
        raise Unsupported("add_argument with no name")
    if nargs is None:
        nargs = 1
    if isinstance(nargs, str):
        if nargs not in ("?", "*", "+"):
            raise Unsupported("unsupported positional nargs")
    elif not isinstance(nargs, int) or isinstance(nargs, bool):
        raise Unsupported("unsupported positional nargs")
    model.positionals.append({"name": plain[0], "nargs": nargs})


def load_model(path):
    """Return the root ParserModel for one script, or None when unsupported."""
    try:
        with open(path, encoding="utf-8") as handle:
            source = handle.read()
        tree = ast.parse(source, filename=path)
    except (OSError, SyntaxError, UnicodeError):
        return None
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    models = {}
    subparsers = {}
    parse_calls = []
    roots = []
    try:
        calls = sorted(
            (node for node in ast.walk(tree) if isinstance(node, ast.Call)),
            key=lambda node: (getattr(node, "lineno", 0), getattr(node, "col_offset", 0)),
        )
        for call in calls:
            func = call.func
            attr = func.attr if isinstance(func, ast.Attribute) else None
            if attr == "ArgumentParser" or (
                isinstance(func, ast.Name) and func.id == "ArgumentParser"
            ):
                if _conditional(parents, call):
                    raise Unsupported("conditional ArgumentParser")
                assign = parents.get(call)
                if not isinstance(assign, ast.Assign) or len(assign.targets) != 1:
                    raise Unsupported("ArgumentParser is not a simple assignment")
                target = assign.targets[0]
                if not isinstance(target, ast.Name):
                    raise Unsupported("ArgumentParser target is not a name")
                if target.id in models:
                    raise Unsupported("parser variable reused")
                add_help = True
                for keyword in call.keywords:
                    if keyword.arg == "add_help":
                        add_help = _literal(keyword.value)
                        if not isinstance(add_help, bool):
                            raise Unsupported("non-boolean add_help")
                model = ParserModel(add_help=add_help)
                models[target.id] = model
                roots.append(model)
                continue
            if attr == "add_subparsers":
                if _conditional(parents, call):
                    raise Unsupported("conditional add_subparsers")
                assign = parents.get(call)
                if not isinstance(assign, ast.Assign) or len(assign.targets) != 1:
                    raise Unsupported("add_subparsers is not assigned")
                target = assign.targets[0]
                receiver = func.value
                if not isinstance(target, ast.Name) or not isinstance(receiver, ast.Name):
                    raise Unsupported("add_subparsers names are not simple")
                parent_model = models.get(receiver.id)
                if parent_model is None or target.id in subparsers:
                    raise Unsupported("add_subparsers receiver is unknown")
                parent_model.has_subparsers = True
                for keyword in call.keywords:
                    if keyword.arg == "required":
                        required = _literal(keyword.value)
                        if not isinstance(required, bool):
                            raise Unsupported("non-boolean subparsers required")
                        parent_model.subparsers_required = required
                subparsers[target.id] = parent_model
                continue
            if attr == "add_parser":
                if _conditional(parents, call):
                    raise Unsupported("conditional add_parser")
                assign = parents.get(call)
                receiver = func.value
                if not isinstance(assign, ast.Assign) or len(assign.targets) != 1:
                    raise Unsupported("add_parser is not assigned")
                target = assign.targets[0]
                if not isinstance(target, ast.Name) or not isinstance(receiver, ast.Name):
                    raise Unsupported("add_parser names are not simple")
                parent_model = subparsers.get(receiver.id)
                if parent_model is None:
                    raise Unsupported("add_parser receiver is unknown")
                if not call.args:
                    raise Unsupported("add_parser has no name")
                name = _literal(call.args[0])
                if not isinstance(name, str) or not name:
                    raise Unsupported("add_parser name is not a string")
                names = [name]
                add_help = True
                for keyword in call.keywords:
                    if keyword.arg == "aliases":
                        aliases = _literal(keyword.value)
                        if not isinstance(aliases, (list, tuple)):
                            raise Unsupported("add_parser aliases are not a list")
                        names.extend(str(alias) for alias in aliases)
                    elif keyword.arg == "add_help":
                        add_help = _literal(keyword.value)
                        if not isinstance(add_help, bool):
                            raise Unsupported("non-boolean add_help")
                child = ParserModel(add_help=add_help)
                for alias in names:
                    parent_model.subcommands[alias] = child
                models[target.id] = child
                continue
            if attr == "add_argument":
                if _conditional(parents, call):
                    raise Unsupported("conditional add_argument")
                receiver = func.value
                if not isinstance(receiver, ast.Name) or receiver.id not in models:
                    raise Unsupported("add_argument receiver is unknown")
                _add_argument(models[receiver.id], call)
                continue
            if attr in ("parse_args", "parse_known_args"):
                receiver = func.value
                if not isinstance(receiver, ast.Name) or receiver.id not in models:
                    raise Unsupported("parse_args receiver is unknown")
                parse_calls.append((receiver.id, attr, models[receiver.id]))
                continue
            if attr == "set_defaults":
                continue
            # A parser object passed to another function could have options
            # added inside that function; do not trust a partial model.
            for arg in call.args:
                if isinstance(arg, ast.Name) and (
                    arg.id in models or arg.id in subparsers
                ):
                    raise Unsupported("parser passed to another function")
            for keyword in call.keywords:
                if isinstance(keyword.value, ast.Name) and (
                    keyword.value.id in models or keyword.value.id in subparsers
                ):
                    raise Unsupported("parser passed to another function")
    except Unsupported:
        return None

    if len(roots) != 1 or not parse_calls:
        return None
    root = roots[0]
    for receiver_id, kind, model in parse_calls:
        if model is not root or kind != "parse_args":
            return None
    if root.has_subparsers and root.positionals:
        return None
    return root


# --------------------------------------------------------------------------- #
# Read shell commands from a run block
# --------------------------------------------------------------------------- #


def _find_heredoc(line):
    """Return the heredoc terminator on one shell line, or None."""
    i = 0
    quote = None
    while i < len(line):
        char = line[i]
        if quote:
            if char == quote:
                quote = None
            elif quote == '"' and char == "\\":
                i += 1
            i += 1
            continue
        if char in "'\"":
            quote = char
            i += 1
            continue
        if char == "\\":
            i += 2
            continue
        if line.startswith("<<", i) and not line.startswith("<<<", i):
            j = i + 2
            if j < len(line) and line[j] == "-":
                j += 1
            while j < len(line) and line[j] in " \t":
                j += 1
            if j < len(line) and line[j] in "'\"":
                quote_char = line[j]
                j += 1
                end = line.find(quote_char, j)
                if end > j:
                    return line[j:end]
            match = re.match(r"[A-Za-z_][A-Za-z0-9_]*", line[j:])
            if match:
                return match.group(0)
        i += 1
    return None


def _split_commands(text):
    segments = []
    buf = []
    quote = None
    depth = 0
    i = 0
    while i < len(text):
        char = text[i]
        if quote:
            buf.append(char)
            if quote == "'":
                if char == "'":
                    quote = None
            else:
                if char == "\\" and i + 1 < len(text):
                    buf.append(text[i + 1])
                    i += 2
                    continue
                if char == '"':
                    quote = None
            i += 1
            continue
        if char in "'\"":
            quote = char
            buf.append(char)
            i += 1
            continue
        if char == "\\" and i + 1 < len(text):
            buf.append(char)
            buf.append(text[i + 1])
            i += 2
            continue
        if char == "$" and i + 1 < len(text) and text[i + 1] == "(":
            depth += 1
            buf.append("$(")
            i += 2
            continue
        if depth:
            buf.append(char)
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            i += 1
            continue
        if char in ";\n":
            segments.append("".join(buf))
            buf = []
            i += 1
            continue
        if text.startswith("&&", i) or text.startswith("||", i):
            segments.append("".join(buf))
            buf = []
            i += 2
            continue
        if char == "|":
            segments.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(char)
        i += 1
    segments.append("".join(buf))
    return segments


def _logical_commands(run, start_line):
    """Yield (line number, normalized command) for each shell command."""
    lines = run.split("\n")
    out = []
    i = 0
    while i < len(lines):
        raw = lines[i]
        terminator = _find_heredoc(raw)
        if terminator is not None:
            i += 1
            while i < len(lines) and lines[i].strip() != terminator:
                i += 1
            i += 1
            continue
        command_line = start_line + i
        buf = raw
        while buf.rstrip().endswith("\\") and i + 1 < len(lines):
            buf = buf.rstrip()[:-1] + " " + lines[i + 1].strip()
            i += 1
        i += 1
        for segment in _split_commands(buf):
            segment = segment.strip()
            if segment and not segment.startswith("#"):
                out.append((command_line, " ".join(segment.split())))
    return out


def _redirect_info(token):
    match = re.match(r"^(?:\d*)(>>?|<)(.*)$", token)
    if not match:
        if token.startswith("&>"):
            return True, token == "&>"
        return None
    rest = match.group(2)
    if rest.startswith("&"):
        return False, False
    if rest == "":
        return True, True
    return False, False


def _strip_redirections(tokens):
    out = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token.startswith("<<<"):
            i += 2 if token == "<<<" else 1
            continue
        info = _redirect_info(token)
        if info is not None:
            needs_operand, _unused = info
            if needs_operand and i + 1 < len(tokens):
                i += 2
            else:
                i += 1
            continue
        if token.isdigit() and i + 1 < len(tokens):
            nxt = tokens[i + 1]
            if re.match(r"^(?:>>?|<)", nxt) and not nxt.startswith("<<"):
                i += 2
                continue
        out.append(token)
        i += 1
    return out


def _python_command(tokens):
    """Return (script_rel, args) for a script call, or None."""
    i = 0
    while i < len(tokens) and ENV_ASSIGN_RE.match(tokens[i]):
        i += 1
    if i < len(tokens) and tokens[i] == "env":
        i += 1
        while i < len(tokens) and (
            ENV_ASSIGN_RE.match(tokens[i]) or tokens[i] in ("-i", "-u")
        ):
            i += 1
    if i >= len(tokens) or not PYTHON_RE.match(os.path.basename(tokens[i])):
        return None
    i += 1
    while i < len(tokens) and tokens[i].startswith("-") and tokens[i] != "-":
        flag = tokens[i]
        if flag in ("-c", "-m"):
            return None
        if flag in ("-W", "-X"):
            i += 2
            continue
        if flag.startswith(("-W", "-X")):
            i += 1
            continue
        if not re.fullmatch(r"-[uBEsSIiObdqv]+", flag):
            return None
        i += 1
    if i >= len(tokens):
        return None
    match = SCRIPT_RE.match(tokens[i])
    if not match:
        return None
    return match.group(1), tokens[i + 1:]


def _uncertain_args(args):
    for token in args:
        if token.startswith("-"):
            continue
        if "$(" in token or "`" in token:
            return True
        if re.search(r"\$\{[^}]*\[[@*]\]", token):
            return True
        if any(char in token for char in "*?["):
            return True
    return False


# --------------------------------------------------------------------------- #
# Check a command against a parser model
# --------------------------------------------------------------------------- #


def _is_option(token):
    return token.startswith("-") and token != "-" and not NEGATIVE_NUMBER_RE.match(token)


def _is_dynamic(token):
    return "$" in token or "{{" in token


def _lookup_option(model, name):
    if name in model.options:
        return model.options[name]
    return None


def _consume_option(model, option, name, args, index, seen):
    """Return the next index after an option and its value, or None on error."""
    mode = option["mode"]
    token = args[index]
    if "=" in token and token.startswith("--"):
        seen.add(name)
        if mode == "none":
            return index + 1
        return index + 1
    seen.add(name)
    if mode == "none":
        return index + 1
    if mode == "one":
        if index + 1 >= len(args):
            raise ValueError("missing:%s" % name)
        nxt = args[index + 1]
        if _is_option(nxt):
            raise ValueError("missing:%s" % name)
        return index + 2
    if mode == "optional":
        if index + 1 < len(args) and not _is_option(args[index + 1]):
            return index + 2
        return index + 1
    if mode == "fixed":
        needed = option["count"]
        if index + needed >= len(args):
            raise ValueError("missing:%s" % name)
        for nxt in args[index + 1:index + 1 + needed]:
            if _is_option(nxt):
                raise ValueError("missing:%s" % name)
        return index + 1 + needed
    # nargs="*" or "+"
    j = index + 1
    while j < len(args) and not _is_option(args[j]):
        j += 1
    if j == index + 1 and option["count"] > 0:
        raise ValueError("missing:%s" % name)
    return j


def _validate_parser(
    model, args, command, is_subcommand, subcommand_name, root=None, root_seen=None
):
    findings = []
    seen = set()
    positionals = []
    root_seen = root_seen if root_seen is not None else set()
    index = 0
    after_double_dash = False
    while index < len(args):
        token = args[index]
        if token == "--" and not after_double_dash:
            after_double_dash = True
            index += 1
            continue
        if not after_double_dash and _is_option(token):
            inline = token.startswith("--") and "=" in token
            name = token.split("=", 1)[0] if inline else token
            option = _lookup_option(model, name)
            if option is not None and option.get("help"):
                return []
            if option is None:
                # A top-level parser option after the subcommand is the
                # exact K-18 mistake, even though the subparser rejects it.
                if is_subcommand and root is not None:
                    top_option = _lookup_option(root, name)
                    if top_option is not None:
                        findings.append(
                            "command `%s`: top-level option `%s` appears after subcommand `%s`. "
                            "argparse only reads top-level options before the subcommand; move "
                            "`%s` before `%s` or accept it on the `%s` parser with "
                            "default=argparse.SUPPRESS (%s)."
                            % (
                                command,
                                name,
                                subcommand_name,
                                name,
                                subcommand_name,
                                subcommand_name,
                                CAUSE,
                            )
                        )
                        root_seen.add(name)
                        try:
                            index = _consume_option(
                                root, top_option, name, args, index, root_seen
                            )
                        except ValueError:
                            index += 1
                        continue
                known = list(model.options)
                if name.startswith("--") or inline:
                    if any(flag.startswith(name) for flag in known):
                        raise Skip()
                    return [
                        "command `%s`: option `%s` is not accepted by %s; check the flag "
                        "name and position (%s)."
                        % (
                            command,
                            name,
                            "subcommand `%s`" % subcommand_name
                            if is_subcommand
                            else "this script",
                            CAUSE,
                        )
                    ]
                # A short option may be a cluster or an alias this checker
                # cannot resolve; leave it alone.
                raise Skip()
            try:
                index = _consume_option(model, option, name, args, index, seen)
            except ValueError as error:
                missing = str(error).split(":", 1)[1]
                findings.append(
                    "command `%s`: option `%s` needs a value but none follows. Add the "
                    "value after the flag (%s)." % (command, missing, CAUSE)
                )
                index += 1
            continue
        positionals.append(token)
        index += 1

    min_count = 0
    max_count = 0
    unbounded = False
    required_names = []
    for positional in model.positionals:
        nargs = positional["nargs"]
        if isinstance(nargs, int):
            min_count += nargs
            max_count += nargs
            required_names.extend([positional["name"]] * nargs)
        elif nargs in ("*", "+"):
            if nargs == "+":
                min_count += 1
                required_names.append(positional["name"])
            unbounded = True
        elif nargs == "?":
            max_count += 1
        else:
            min_count += 1
            max_count += 1
            required_names.append(positional["name"])
    if len(positionals) < min_count:
        missing = required_names[len(positionals):]
        findings.append(
            "command `%s`: missing required positional argument%s %s. Add it "
            "before the options (%s)."
            % (
                command,
                "s" if len(missing) != 1 else "",
                ", ".join("`%s`" % name for name in missing),
                CAUSE,
            )
        )
    if not unbounded and len(positionals) > max_count:
        extra = positionals[max_count:]
        if any(_is_dynamic(token) for token in positionals):
            raise Skip()
        findings.append(
            "command `%s`: unexpected positional argument%s %s (at most %d accepted). "
            "If this is a flag value, put the flag name before it (%s)."
            % (
                command,
                "s" if len(extra) != 1 else "",
                ", ".join("`%s`" % token for token in extra),
                max_count,
                CAUSE,
            )
        )

    reported_required = set()
    for flag, option in model.options.items():
        if not option["required"] or id(option) in reported_required:
            continue
        flags = [name for name, item in model.options.items() if item is option]
        if any(name in seen for name in flags):
            continue
        reported_required.add(id(option))
        canonical = next((name for name in flags if name.startswith("--")), flags[0])
        findings.append(
            "command `%s`: required option `%s` is missing; add it with a value (%s)."
            % (command, canonical, CAUSE)
        )

    if is_subcommand and root is not None:
        reported_root = set()
        for flag, option in root.options.items():
            if not option["required"] or id(option) in reported_root:
                continue
            flags = [name for name, item in root.options.items() if item is option]
            if any(name in root_seen for name in flags):
                continue
            reported_root.add(id(option))
            canonical = next((name for name in flags if name.startswith("--")), flags[0])
            findings.append(
                "command `%s`: required top-level option `%s` is missing; add it "
                "before subcommand `%s` (%s)."
                % (command, canonical, subcommand_name, CAUSE)
            )
    return findings


def _validate_command(model, args, command):
    if _uncertain_args(args):
        raise Skip()
    if model.has_subparsers:
        root = model
        index = 0
        root_seen = set()
        while index < len(args):
            token = args[index]
            if token == "--":
                raise Skip()
            if _is_option(token):
                inline = token.startswith("--") and "=" in token
                name = token.split("=", 1)[0] if inline else token
                option = _lookup_option(root, name)
                if option is not None and option.get("help"):
                    return []
                if option is None:
                    if not name.startswith("--"):
                        raise Skip()
                    if any(flag.startswith(name) for flag in root.options):
                        raise Skip()
                    return [
                        "command `%s`: option `%s` is not accepted by this script; "
                        "check the flag name and position (%s)."
                        % (command, name, CAUSE)
                    ]
                try:
                    index = _consume_option(root, option, name, args, index, root_seen)
                except ValueError as error:
                    missing = str(error).split(":", 1)[1]
                    return [
                        "command `%s`: option `%s` needs a value but none follows. "
                        "Add the value after the flag (%s)." % (command, missing, CAUSE)
                    ]
                continue
            if token in root.subcommands:
                subcommand = token
                submodel = root.subcommands[token]
                return _validate_parser(
                    submodel,
                    args[index + 1:],
                    command,
                    True,
                    subcommand,
                    root=root,
                    root_seen=root_seen,
                )
            if _is_dynamic(token):
                raise Skip()
            names = sorted(root.subcommands)
            return [
                "command `%s`: unknown subcommand `%s`; expected one of %s (%s)."
                % (command, token, ", ".join("`%s`" % name for name in names), CAUSE)
            ]
        if root.subparsers_required:
            names = sorted(root.subcommands)
            return [
                "command `%s`: missing required subcommand; expected one of %s (%s)."
                % (command, ", ".join("`%s`" % name for name in names), CAUSE)
            ]
        return _validate_parser(root, args, command, False, "", root_seen=root_seen)
    return _validate_parser(model, args, command, False, "")


# --------------------------------------------------------------------------- #
# Check a checkout
# --------------------------------------------------------------------------- #


def _workflow_rels(root):
    paths, _problems = check_workflows.workflow_scan(root)
    return [
        os.path.relpath(path, root).replace(os.sep, "/")
        for path in paths
    ]


def _run_start_line(doc, spath):
    path = spath + ("run",)
    if (path + ("#block",)) in doc.lines:
        return doc.lines[path + ("#block",)]
    return doc.line(path)


def check_findings(root, repo_name=""):
    """Return every P38 finding in one checkout as tuples for check_all.py."""
    root = os.path.abspath(root)
    findings = []
    model_cache = {}

    def model_for(rel):
        if rel not in model_cache:
            path = os.path.join(root, *rel.split("/"))
            if not os.path.isfile(path):
                model_cache[rel] = None
            else:
                model_cache[rel] = load_model(path)
        return model_cache[rel]

    paths, problems = check_workflows.workflow_scan(root)
    for rel, problem in problems:
        findings.append(
            finding_tuple(
                rel,
                1,
                "%s The workflow commands cannot be checked." % problem,
                repo_name,
            )
        )
    for path in paths:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        try:
            text = check_workflows.read_workflow_file(path)
        except check_workflows.WorkflowReadError as error:
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow %s The workflow commands cannot be checked." % error,
                    repo_name,
                )
            )
            continue
        is_flow_root, flow_problem = check_workflows.flow_root_state(text)
        if is_flow_root:
            if flow_problem is not None:
                findings.append(
                    finding_tuple(
                        rel,
                        1,
                        "workflow cannot be parsed (%s). The workflow commands cannot be checked."
                        % flow_problem,
                        repo_name,
                    )
                )
            continue
        try:
            doc = check_workflows.load_yaml(text, strict=True)
        except Exception as error:  # noqa: BLE001 - a bad workflow must still get a finding
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow cannot be parsed (%s). The workflow commands cannot be checked."
                    % check_workflows.short_text(error),
                    repo_name,
                )
            )
            continue
        problem = check_workflows.workflow_structure_problem(doc)
        if problem:
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "%s. The workflow commands cannot be checked." % problem,
                    repo_name,
                )
            )
            continue
        for _job, _index, step, spath in check_workflows.steps_of(doc):
            run = check_workflows.run_text(step)
            if not run or "scripts/" not in run:
                continue
            start = _run_start_line(doc, spath)
            for line, command in _logical_commands(run, start):
                try:
                    tokens = shlex.split(command, comments=True, posix=True)
                except ValueError:
                    continue
                tokens = _strip_redirections(tokens)
                found = _python_command(tokens)
                if found is None:
                    continue
                script_rel, args = found
                model = model_for(script_rel)
                if model is None:
                    continue
                try:
                    messages = _validate_command(model, args, command)
                except Skip:
                    continue
                for message in messages:
                    findings.append(finding_tuple(rel, line, message, repo_name))

    unique, seen = [], set()
    for item in findings:
        if item in seen:
            continue
        seen.add(item)
        unique.append(item)
    unique.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    return unique


def check(root, repo_name=""):
    """Return a list of finding lines in the format the checker uses."""
    return [
        finding(rel, line, message, repo_name)
        for rel, line, rule, message in check_findings(root, repo_name)
        if rule == RULE
    ]


def contract_repos(path):
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    repos = data.get("repos") if isinstance(data, dict) else None
    if not isinstance(repos, dict) or not repos:
        raise ValueError("%s has no `repos` object with at least one repository." % path)
    return sorted(str(name) for name in repos)


def find_clone(clones, repo_name):
    if not os.path.isdir(clones):
        return None
    short = repo_name.split("/", 1)[-1]
    direct = os.path.join(clones, short)
    if os.path.isdir(direct):
        return direct
    flat = repo_name.replace("/", "-")
    for entry in sorted(os.listdir(clones)):
        candidate = os.path.join(clones, entry)
        if not os.path.isdir(candidate):
            continue
        if entry == flat or entry == repo_name:
            return candidate
    return None


def main(argv=None):
    parser = check_workflows.PlainArgumentParser(
        description="Reject workflow commands that call repo scripts with bad arguments."
    )
    parser.add_argument("root", nargs="?", default=".", help="root of the repository to check")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    parser.add_argument(
        "--clones",
        default=None,
        help="also check every repo in the contract that has a checkout in this folder",
    )
    parser.add_argument(
        "--contract",
        default=None,
        help="path to contract.json (default <root>/contract/contract.json)",
    )
    try:
        args = parser.parse_args(argv)
    except ValueError as error:
        print("Error: %s" % check_workflows.short_text(error, 240), file=sys.stderr)
        return 1

    root = os.path.abspath(args.root)
    repo_name = args.repo_name or os.path.basename(os.path.normpath(root))
    try:
        findings = check_findings(root, repo_name)
        if args.clones:
            contract = args.contract or os.path.join(root, CONTRACT)
            clones = os.path.abspath(args.clones)
            root_real = os.path.realpath(root)
            for listed in contract_repos(contract):
                if listed == repo_name:
                    continue
                clone = find_clone(clones, listed)
                if clone is None or os.path.realpath(clone) == root_real:
                    continue
                findings.extend(check_findings(clone, listed))
        findings.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        findings = [
            (
                "checker",
                1,
                RULE,
                "the check itself failed (%s: %s). A run that fails is not a clean run. "
                "Read the log and fix scripts/check_workflow_arguments.py."
                % (type(error).__name__, check_workflows.short_text(error)),
            )
        ]
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
