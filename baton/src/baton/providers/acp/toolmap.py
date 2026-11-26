"""Toolmap module."""

from __future__ import annotations

import os
import re
import shlex

from baton.events import (
    ACTION_DELETE_FILE,
    ACTION_EDIT_FILE,
    ACTION_EXECUTE,
    ACTION_FETCH,
    ACTION_MOVE_FILE,
    ACTION_OTHER,
    ACTION_READ_FILE,
    ACTION_SEARCH,
    ACTION_SPAWN_SUBAGENT,
    ACTION_SWITCH_MODE,
    ACTION_THINK,
    ACTION_WRITE_FILE,
)

NAME_ACTIONS: dict[str, str] = {
    "read": ACTION_READ_FILE,
    "readfile": ACTION_READ_FILE,
    "cat": ACTION_READ_FILE,
    "head": ACTION_READ_FILE,
    "tail": ACTION_READ_FILE,
    "bat": ACTION_READ_FILE,
    "less": ACTION_READ_FILE,
    "view": ACTION_READ_FILE,
    "write": ACTION_WRITE_FILE,
    "writefile": ACTION_WRITE_FILE,
    "tee": ACTION_WRITE_FILE,
    "edit": ACTION_EDIT_FILE,
    "editfile": ACTION_EDIT_FILE,
    "multiedit": ACTION_EDIT_FILE,
    "patch": ACTION_EDIT_FILE,
    "apply_patch": ACTION_EDIT_FILE,
    "rm": ACTION_DELETE_FILE,
    "remove": ACTION_DELETE_FILE,
    "delete": ACTION_DELETE_FILE,
    "unlink": ACTION_DELETE_FILE,
    "mv": ACTION_MOVE_FILE,
    "move": ACTION_MOVE_FILE,
    "rename": ACTION_MOVE_FILE,
    "grep": ACTION_SEARCH,
    "rg": ACTION_SEARCH,
    "ripgrep": ACTION_SEARCH,
    "glob": ACTION_SEARCH,
    "find": ACTION_SEARCH,
    "search": ACTION_SEARCH,
    "ls": ACTION_SEARCH,
    "bash": ACTION_EXECUTE,
    "sh": ACTION_EXECUTE,
    "shell": ACTION_EXECUTE,
    "zsh": ACTION_EXECUTE,
    "execute": ACTION_EXECUTE,
    "exec": ACTION_EXECUTE,
    "run": ACTION_EXECUTE,
    "cmd": ACTION_EXECUTE,
    "powershell": ACTION_EXECUTE,
    "think": ACTION_THINK,
    "plan": ACTION_THINK,
    "todowrite": ACTION_THINK,
    "todoread": ACTION_THINK,
    "fetch": ACTION_FETCH,
    "webfetch": ACTION_FETCH,
    "curl": ACTION_FETCH,
    "wget": ACTION_FETCH,
    "http": ACTION_FETCH,
    "task": ACTION_SPAWN_SUBAGENT,
    "agent": ACTION_SPAWN_SUBAGENT,
    "delegate": ACTION_SPAWN_SUBAGENT,
    "spawn": ACTION_SPAWN_SUBAGENT,
    "switch_mode": ACTION_SWITCH_MODE,
    "setmode": ACTION_SWITCH_MODE,
}


KIND_ACTIONS: dict[str, str] = {
    "read": ACTION_READ_FILE,
    "edit": ACTION_EDIT_FILE,
    "delete": ACTION_DELETE_FILE,
    "move": ACTION_MOVE_FILE,
    "search": ACTION_SEARCH,
    "execute": ACTION_EXECUTE,
    "think": ACTION_THINK,
    "fetch": ACTION_FETCH,
    "switch_mode": ACTION_SWITCH_MODE,
    "other": ACTION_OTHER,
}


_SHELL_LIKE = {"bash", "sh", "shell", "zsh", "execute", "exec", "run", "cmd", "powershell"}


_COMMAND_ASSIST_ACTIONS = {ACTION_READ_FILE, ACTION_SEARCH, ACTION_FETCH}


def resolve(
    name: str | None, raw_input: object, acp_kind: str | None, workdir: str
) -> tuple[str, list[str]]:
    """Resolve."""
    action = ACTION_OTHER
    lowered = (name or "").strip().lower()
    command = _find_command_string(raw_input)

    if lowered in _SHELL_LIKE:
        if command:
            analyzed_action, tokens = analyze_command(command)
            return analyzed_action, [to_absolute(t, workdir) for t in tokens]
        if lowered in NAME_ACTIONS:
            action = NAME_ACTIONS[lowered]
        return action, _structured_targets(raw_input, workdir)

    if lowered in NAME_ACTIONS:
        action = NAME_ACTIONS[lowered]

    if action == ACTION_OTHER and acp_kind:
        action = KIND_ACTIONS.get(acp_kind, ACTION_OTHER)

    targets = _structured_targets(raw_input, workdir)
    if not targets and command and action in _COMMAND_ASSIST_ACTIONS:
        _, tokens = analyze_command(command)
        targets = [to_absolute(t, workdir) for t in tokens]
    return action, targets


_REDIRECT_OP = re.compile(r"^(?P<fd>\d*)(?P<op>>>|>|&>>|&>|>&|>\||<)$")


_STAGE_SEPARATORS = {"|", "||", ";", "&&", "&", "|&"}


_PREFIX_WORDS = {"sudo", "env", "nohup", "nice", "time", "timeout", "xargs", "command", "exec"}


_FLAG_ARGS: dict[str, frozenset[str]] = {
    "grep": frozenset({"-e", "--regexp", "--exclude"}),
    "egrep": frozenset({"-e", "--regexp"}),
    "fgrep": frozenset({"-e", "--regexp"}),
    "rg": frozenset({"-e", "--regexp", "-g", "--glob", "--pre"}),
    "sed": frozenset({"-f", "--file", "-e"}),
    "awk": frozenset({"-f", "--file", "-i"}),
    "head": frozenset({"-n"}),
    "tail": frozenset({"-n"}),
    "curl": frozenset({"-H", "-A", "-d", "--data", "-u", "-X", "--retry", "-m", "--max-time"}),
    "wget": frozenset({"-o", "--output-file", "-q", "--timeout"}),
}


_READ_HEADS = {"cat", "head", "tail", "less", "bat", "nl", "wc", "od", "md5sum", "sha1sum"}

_SEARCH_HEADS = {"grep", "egrep", "fgrep", "rg", "find", "fd", "ls", "diff"}

_EXPR_HEADS = {"sed", "awk", "grep", "egrep", "fgrep", "rg"}

_WRITE_HEADS = {"tee", "touch", "truncate", "install"}
_MOVE_HEADS = {"mv", "rename"}
_DELETE_HEADS = {"rm", "rmdir", "unlink", "shred"}


_ACTION_RANK: dict[str, int] = {
    ACTION_EDIT_FILE: 5,
    ACTION_WRITE_FILE: 5,
    ACTION_MOVE_FILE: 5,
    ACTION_DELETE_FILE: 5,
    ACTION_READ_FILE: 4,
    ACTION_SEARCH: 3,
    ACTION_FETCH: 2,
    ACTION_EXECUTE: 1,
    ACTION_OTHER: 0,
}


_PATH_CHARS = re.compile(r"^[A-Za-z0-9._~/@+,-]+$")
_URL_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_NUMBERISH = re.compile(r"^[0-9][0-9.]*$")


def analyze_command(command: str) -> tuple[str, list[str]]:
    """Analyze command."""
    tokens = _tokenize(_strip_heredocs(command))
    if not tokens:
        return ACTION_OTHER, []
    stages = [_analyze_stage(stage) for stage in _split_stages(tokens)]
    with_targets = [(action, targets) for action, targets in stages if targets]
    if with_targets:
        best = max(with_targets, key=lambda item: _ACTION_RANK.get(item[0], 0))
    else:
        best = next(
            ((action, targets) for action, targets in stages if action != ACTION_OTHER),
            (ACTION_OTHER, []),
        )

    if best[0] in (ACTION_OTHER, ACTION_EXECUTE, ACTION_FETCH):
        return best[0], []
    return best


def _analyze_stage(tokens: list[str]) -> tuple[str, list[str]]:
    """Analyze stage."""
    if not tokens:
        return ACTION_OTHER, []
    redirects, rest = _extract_redirects(tokens)
    body = _drop_prefixes(rest)
    if not body:
        return (ACTION_WRITE_FILE, redirects) if redirects else (ACTION_OTHER, [])
    head = body[0]

    if head in ("sed", "awk"):
        flags = [t for t in body[1:] if t.startswith("-")]
        in_place = head == "sed" and any(f.startswith(("-i", "--in-place")) for f in flags)
        if head == "awk" and any(f.startswith(("-i", "--include")) for f in flags):
            in_place = True
        args, _ = _positional(body, head)
        if in_place:
            return ACTION_EDIT_FILE, [a for a in args if _plausible_path(a)]
        if head == "sed":
            return ACTION_READ_FILE, [a for a in args if _plausible_path(a)]
        return ACTION_OTHER, []

    stage_action, stage_targets = _write_head_action(body, head, redirects)
    if stage_action != ACTION_OTHER:
        return stage_action, stage_targets

    if redirects:
        return ACTION_WRITE_FILE, redirects

    if head in _READ_HEADS:
        args, _ = _positional(body, head)
        return ACTION_READ_FILE, [a for a in args if _plausible_path(a)]
    if head in _SEARCH_HEADS:
        args, _ = _positional(body, head)
        return ACTION_SEARCH, [a for a in args if _plausible_path(a)]

    if head in ("curl", "wget"):
        outputs = _output_flag_targets(body)
        if outputs:
            return ACTION_WRITE_FILE, outputs
        return ACTION_FETCH, []

    return ACTION_EXECUTE, []


def _write_head_action(body: list[str], head: str, redirects: list[str]) -> tuple[str, list[str]]:
    """Write head action."""
    targets: list[str] = []
    if head in _WRITE_HEADS:
        args, _ = _positional(body, head)
        targets = [a for a in args if _plausible_path(a)]
        action = ACTION_WRITE_FILE
    elif head == "cp":
        args, _ = _positional(body, head)
        files = [a for a in args if _plausible_path(a)]

        targets = files[-1:] if len(files) >= 2 else []
        action = ACTION_WRITE_FILE if targets else ACTION_OTHER
    elif head == "dd":
        targets = [t[3:] for t in body[1:] if t.startswith("of=") and _plausible_path(t[3:])]
        action = ACTION_WRITE_FILE if targets else ACTION_OTHER
    elif head in _MOVE_HEADS:
        args, _ = _positional(body, head)
        files = [a for a in args if _plausible_path(a)]
        targets = files[-1:] if len(files) >= 2 else []
        action = ACTION_MOVE_FILE if targets else ACTION_OTHER
    elif head in _DELETE_HEADS:
        args, _ = _positional(body, head)
        targets = [a for a in args if _plausible_path(a)]
        action = ACTION_DELETE_FILE if targets else ACTION_OTHER
    else:
        return ACTION_OTHER, []
    if redirects:
        action = ACTION_WRITE_FILE
        for redirect in redirects:
            if redirect not in targets:
                targets.append(redirect)
    return action, targets


def _output_flag_targets(body: list[str]) -> list[str]:
    """Output flag targets."""
    outputs: list[str] = []
    skip = False
    for token in body[1:]:
        if skip:
            skip = False
            if _plausible_path(token):
                outputs.append(token)
            continue
        if token in ("-o", "--output"):
            skip = True
            continue
        if token.startswith("--output-document=") and _plausible_path(token[19:]):
            outputs.append(token[19:])
    return outputs


def _positional(body: list[str], head: str) -> tuple[list[str], bool]:
    """Positional."""
    skip_next = _FLAG_ARGS.get(head, frozenset())
    positional: list[str] = []
    expr_consumed = False
    skip = False
    for token in body[1:]:
        if skip:
            skip = False
            if head in _EXPR_HEADS and not expr_consumed:
                expr_consumed = True
            continue
        if token in skip_next:
            skip = True
            continue
        if token.startswith("-") and token != "-":
            continue
        positional.append(token)

    if head in _EXPR_HEADS and positional and not expr_consumed:
        positional = [t for t in positional if t.strip()]
        positional = positional[1:] if positional else []
    return positional, expr_consumed


def _extract_redirects(tokens: list[str]) -> tuple[list[str], list[str]]:
    """Extract redirects."""
    redirects: list[str] = []
    rest: list[str] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        match = _REDIRECT_OP.match(token)
        if not match:
            rest.append(token)
            index += 1
            continue
        op = match.group("op")
        target = tokens[index + 1] if index + 1 < len(tokens) else None
        index += 2 if target is not None else 1
        if op == "<" or target is None:
            continue

        if target.startswith("&") or (op == ">&" and target.isdigit()):
            continue

        if target.rstrip("/") == "/dev/null":
            continue
        redirects.append(target)
    return redirects, rest


def _split_stages(tokens: list[str]) -> list[list[str]]:
    """Split stages."""
    stages: list[list[str]] = []
    current: list[str] = []
    for token in tokens:
        if token in _STAGE_SEPARATORS:
            if current:
                stages.append(current)
            current = []
        else:
            current.append(token)
    if current:
        stages.append(current)
    return stages


def _drop_prefixes(tokens: list[str]) -> list[str]:
    """Drop prefixes."""
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if re.match(r"^[A-Za-z_]\w*=", token):
            index += 1
            continue
        if token in _PREFIX_WORDS:
            index += 1
            if token == "timeout" and index < len(tokens):
                if re.match(r"^\d+(\.\d+)?[smh]?$", tokens[index]):
                    index += 1
            elif token == "env" and index < len(tokens) and tokens[index] == "-u":
                index += 2
            continue
        break
    return tokens[index:]


_HEREDOC_START = re.compile(r"<<-?\s*(?P<q>['\"]?)(?P<mark>[A-Za-z_][A-Za-z0-9_-]*)\1")


def _strip_heredocs(command: str) -> str:
    """Strip heredocs."""
    pieces: list[str] = []
    consumed = 0
    for match in _HEREDOC_START.finditer(command):
        if match.start() < consumed:
            continue
        marker = match.group("mark")
        end_marker = re.compile(rf"(?m)^[ \t]*{re.escape(marker)}[ \t]*$")
        end = end_marker.search(command, match.end())
        pieces.append(command[consumed : match.start()])
        consumed = end.end() if end else len(command)
    pieces.append(command[consumed:])
    return "".join(pieces)


def _tokenize(command: str) -> list[str]:
    """Tokenize."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        return list(lexer)
    except ValueError:
        return []


def _plausible_path(token: str) -> bool:
    """Plausible path."""
    if not token or token in {".", "..", "-", "/"}:
        return False
    if token.startswith("-"):
        return False
    if not _PATH_CHARS.match(token):
        return False
    if "://" in token or _URL_SCHEME.match(token):
        return False
    return not _NUMBERISH.match(token)


def to_absolute(path: str, workdir: str) -> str:
    """To absolute."""
    expanded = os.path.expanduser(path)
    if os.path.isabs(expanded):
        return os.path.normpath(expanded)
    return os.path.normpath(os.path.join(workdir, expanded))


def _find_command_string(raw_input: object) -> str | None:
    """Find command string."""
    if not isinstance(raw_input, dict):
        return None
    for key in ("command", "cmd", "script", "shell"):
        value = raw_input.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return None


def clean_targets(targets: list[str], workdir: str) -> list[str]:
    """Clean targets."""
    workdir_abs = os.path.abspath(workdir)
    cleaned: list[str] = []
    for path in targets:
        abs_path = os.path.abspath(path)
        if abs_path == workdir_abs:
            continue
        if os.path.isdir(abs_path):
            continue
        if path not in cleaned:
            cleaned.append(path)
    return cleaned


def _structured_targets(raw_input: object, workdir: str) -> list[str]:
    """Structured targets."""
    paths: list[str] = []

    def push(value: object) -> None:
        if isinstance(value, str) and value.strip() and _plausible_path(value.strip()):
            paths.append(to_absolute(value.strip(), workdir))

    if isinstance(raw_input, dict):
        for key in ("file_path", "path", "target_file", "filepath", "file", "notebook_path"):
            value = raw_input.get(key)
            if isinstance(value, str):
                push(value)
            elif isinstance(value, list):
                for item in value:
                    push(item)
    elif isinstance(raw_input, str):
        push(raw_input)

    seen: set[str] = set()
    return [p for p in paths if not (p in seen or seen.add(p))]
